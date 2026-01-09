"""
Gemini API client for extracting data from pharmaceutical PDF images.
"""
import json
import logging
import time
from typing import Dict, List, Optional, Any
from PIL import Image
import google.generativeai as genai

import config

logger = logging.getLogger(__name__)


class GeminiClient:
    """Client for interacting with Google Gemini Vision API."""

    # Prompt templates for different page types
    PROMPTS = {
        "credit_note": """Extract the Credit Note Number from this document.
The Credit Note Number typically starts with "GACR" followed by numbers.
Return JSON only: {"credit_note_number": "GACR0000808"}
If not found, return: {"credit_note_number": null}""",

        "claim_letter": """Extract all product rows from this pharmaceutical claim letter table.
Look for a table with columns like Product, Batch, Qty, PTS NC, and Supply Rate.
Return JSON only:
{
  "products": [
    {
      "product": "SEROFLO 250 RC",
      "batch": "4SA1128",
      "qty": 100,
      "pts": 657.34,
      "supply_rate": 594,
      "confidence": "high"
    }
  ]
}
Set confidence as "high", "medium", or "low" based on text clarity.
Make sure to extract ALL products from the table.
For batch numbers, be careful to distinguish between letter O and number 0.""",

        "yeti_invoice": """This is a PHARMACHEM DISTRIBUTORS invoice (YETI PHARMACHEM).
Extract the Invoice Number and all product rows with Batch and MRP.
Invoice numbers typically start with "FASR" or "GASR".
Return JSON only:
{
  "invoice_number": "FASR0007491",
  "items": [
    {
      "batch": "4SA1128",
      "mrp": 521.69,
      "confidence": "high"
    }
  ]
}
Set confidence as "high", "medium", or "low" based on text clarity.
Make sure to extract ALL items from the invoice.
For batch numbers, be careful to distinguish between letter O and number 0.""",

        "page_type": """Analyze this pharmaceutical document page and determine its type.
Return JSON only:
{
  "page_type": "credit_note|claim_letter|yeti_invoice|ignore",
  "confidence": "high|medium|low",
  "reason": "brief explanation"
}

Page types:
- credit_note: Contains "CREDIT NOTE" header
- claim_letter: Contains product table with "Claims Settlement" or "SUPPLY RATE" column
- yeti_invoice: Contains "PHARMACHEM DISTRIBUTORS PVT. LTD." header with invoice (FASR/GASR series)
- ignore: Medicine Centre invoices (IASR series), emails, or other pages"""
    }

    # Available model names to try (in order of preference)
    MODEL_NAMES = [
        'gemini-1.5-flash-latest',
        'gemini-1.5-flash',
        'gemini-1.5-pro-latest',
        'gemini-2.0-flash-exp',
    ]

    def __init__(self, api_key: str = None, model_name: str = None):
        """
        Initialize Gemini client.

        Args:
            api_key: Gemini API key. If not provided, uses config.GEMINI_API_KEY
            model_name: Specific model name to use. If not provided, uses config or auto-detects.
        """
        self.api_key = api_key or config.GEMINI_API_KEY
        genai.configure(api_key=self.api_key)

        # Determine model name: parameter > config > auto-detect
        model_to_use = model_name or getattr(config, 'GEMINI_MODEL_NAME', '') or None

        # Use specified model or find available one
        if model_to_use:
            self.model = genai.GenerativeModel(model_to_use)
            logger.info(f"Using specified model: {model_to_use}")
        else:
            self.model = self._find_available_model()

        self.last_request_time = 0
        self.request_delay = config.REQUEST_DELAY

    def _find_available_model(self):
        """
        Find an available Gemini model that supports vision.

        Returns:
            GenerativeModel instance
        """
        # First try to list available models
        try:
            available_models = []
            for model in genai.list_models():
                if 'generateContent' in [m for m in model.supported_generation_methods]:
                    available_models.append(model.name)
            logger.info(f"Available models: {available_models}")

            # Try our preferred models in order
            for model_name in self.MODEL_NAMES:
                full_name = f"models/{model_name}"
                if full_name in available_models or model_name in available_models:
                    logger.info(f"Selected model: {model_name}")
                    return genai.GenerativeModel(model_name)

            # Fallback to first available model that looks like it supports vision
            for model_name in available_models:
                if 'gemini' in model_name.lower() and ('flash' in model_name.lower() or 'pro' in model_name.lower()):
                    clean_name = model_name.replace('models/', '')
                    logger.info(f"Using fallback model: {clean_name}")
                    return genai.GenerativeModel(clean_name)

        except Exception as e:
            logger.warning(f"Could not list models: {e}")

        # Default fallback
        default_model = 'gemini-1.5-flash-latest'
        logger.info(f"Using default model: {default_model}")
        return genai.GenerativeModel(default_model)

    def _rate_limit(self):
        """Apply rate limiting between requests."""
        elapsed = time.time() - self.last_request_time
        if elapsed < self.request_delay:
            sleep_time = self.request_delay - elapsed
            logger.debug(f"Rate limiting: sleeping for {sleep_time:.2f}s")
            time.sleep(sleep_time)
        self.last_request_time = time.time()

    def _make_request(self, image: Image.Image, prompt: str, retries: int = None) -> str:
        """
        Make a request to Gemini API with retry logic.

        Args:
            image: PIL Image to analyze
            prompt: Prompt for the model
            retries: Number of retries (default from config)

        Returns:
            Response text from the model
        """
        retries = retries if retries is not None else config.MAX_RETRIES
        backoff = config.INITIAL_BACKOFF

        for attempt in range(retries + 1):
            try:
                self._rate_limit()
                response = self.model.generate_content([prompt, image])
                return response.text
            except Exception as e:
                error_str = str(e)
                error_msg = error_str.lower()

                # Non-retryable errors - fail immediately
                if "404" in error_str or "not found" in error_msg:
                    logger.error(f"Model not found error (non-retryable): {e}")
                    raise
                if "401" in error_str or "403" in error_str or "invalid api key" in error_msg:
                    logger.error(f"Authentication error (non-retryable): {e}")
                    raise
                if "400" in error_str and "invalid" in error_msg:
                    logger.error(f"Invalid request error (non-retryable): {e}")
                    raise

                # Check for rate limiting - these are retryable
                if "429" in error_str or "rate" in error_msg or "quota" in error_msg or "resource" in error_msg:
                    if attempt < retries:
                        wait_time = backoff * (2 ** attempt)
                        logger.warning(f"Rate limited. Waiting {wait_time}s before retry {attempt + 1}")
                        time.sleep(wait_time)
                        continue

                # Other errors - retry with backoff
                if attempt < retries:
                    wait_time = backoff * (2 ** attempt)
                    logger.warning(f"API error: {e}. Retrying in {wait_time}s (attempt {attempt + 1})")
                    time.sleep(wait_time)
                    continue

                logger.error(f"Failed after {retries} retries: {e}")
                raise

    def _parse_json_response(self, response: str) -> Dict:
        """
        Parse JSON from Gemini response.

        Args:
            response: Raw response text from Gemini

        Returns:
            Parsed JSON as dictionary
        """
        # Clean up response - remove markdown code blocks if present
        text = response.strip()
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse JSON: {e}\nRaw response: {response}")
            return {"error": "JSON parse error", "raw_response": response}

    def detect_page_type(self, image: Image.Image) -> Dict:
        """
        Detect the type of a document page.

        Args:
            image: PIL Image of the page

        Returns:
            Dictionary with page_type, confidence, and reason
        """
        try:
            response = self._make_request(image, self.PROMPTS["page_type"])
            return self._parse_json_response(response)
        except Exception as e:
            logger.error(f"Failed to detect page type: {e}")
            return {"page_type": "ignore", "confidence": "low", "error": str(e)}

    def extract_credit_note(self, image: Image.Image) -> Dict:
        """
        Extract credit note number from a credit note page.

        Args:
            image: PIL Image of the credit note page

        Returns:
            Dictionary with credit_note_number
        """
        try:
            response = self._make_request(image, self.PROMPTS["credit_note"])
            return self._parse_json_response(response)
        except Exception as e:
            logger.error(f"Failed to extract credit note: {e}")
            return {"credit_note_number": None, "error": str(e)}

    def extract_claim_letter(self, image: Image.Image) -> Dict:
        """
        Extract product data from a claim letter page.

        Args:
            image: PIL Image of the claim letter page

        Returns:
            Dictionary with products list
        """
        try:
            response = self._make_request(image, self.PROMPTS["claim_letter"])
            return self._parse_json_response(response)
        except Exception as e:
            logger.error(f"Failed to extract claim letter: {e}")
            return {"products": [], "error": str(e)}

    def extract_yeti_invoice(self, image: Image.Image) -> Dict:
        """
        Extract data from a YETI PHARMACHEM invoice page.

        Args:
            image: PIL Image of the invoice page

        Returns:
            Dictionary with invoice_number and items list
        """
        try:
            response = self._make_request(image, self.PROMPTS["yeti_invoice"])
            return self._parse_json_response(response)
        except Exception as e:
            logger.error(f"Failed to extract YETI invoice: {e}")
            return {"invoice_number": None, "items": [], "error": str(e)}

    def extract_page_data(self, image: Image.Image, page_type: str) -> Dict:
        """
        Extract data from a page based on its type.

        Args:
            image: PIL Image of the page
            page_type: Type of page ('credit_note', 'claim_letter', 'yeti_invoice')

        Returns:
            Extracted data dictionary
        """
        if page_type == "credit_note":
            return self.extract_credit_note(image)
        elif page_type == "claim_letter":
            return self.extract_claim_letter(image)
        elif page_type == "yeti_invoice":
            return self.extract_yeti_invoice(image)
        else:
            return {"page_type": "ignored"}


def create_client(api_key: str = None) -> GeminiClient:
    """
    Create a Gemini client instance.

    Args:
        api_key: Optional API key. Uses environment variable if not provided.

    Returns:
        GeminiClient instance
    """
    return GeminiClient(api_key=api_key)
