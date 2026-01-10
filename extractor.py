"""
Main extraction module for pharmaceutical PDF data extraction.
Orchestrates the PDF processing, data extraction, and validation pipeline.
Supports multiple extraction methods: Gemini AI, MinerU, or hybrid.
"""
import json
import logging
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Generator
from datetime import datetime

from tqdm import tqdm

import config
from pdf_processor import PDFProcessor, get_unprocessed_pdfs, move_pdf
from gemini_client import GeminiClient
from data_validator import DataValidator, validate_and_categorize
from excel_handler import ExcelHandler

# Import MinerU processor (optional)
try:
    from mineru_processor import MinerUProcessor, PharmaPDFParser, MINERU_AVAILABLE
except ImportError:
    MINERU_AVAILABLE = False
    MinerUProcessor = None
    PharmaPDFParser = None

logger = logging.getLogger(__name__)


class PDFExtractor:
    """Main class for extracting data from pharmaceutical PDFs."""

    def __init__(self, api_key: str = None, extraction_method: str = None):
        """
        Initialize the PDF extractor.

        Args:
            api_key: Gemini API key (uses config if not provided)
            extraction_method: 'gemini', 'mineru', or 'hybrid' (uses config if not provided)
        """
        self.pdf_processor = PDFProcessor()
        self.validator = DataValidator()
        self.excel_handler = ExcelHandler()

        # Determine extraction method
        self.extraction_method = extraction_method or getattr(config, 'EXTRACTION_METHOD', 'gemini')
        logger.info(f"Extraction method: {self.extraction_method}")

        # Initialize Gemini client (used for gemini and hybrid methods)
        if self.extraction_method in ('gemini', 'hybrid'):
            self.gemini_client = GeminiClient(api_key=api_key)
        else:
            self.gemini_client = None

        # Initialize MinerU processor (used for mineru and hybrid methods)
        if self.extraction_method in ('mineru', 'hybrid') and MINERU_AVAILABLE:
            mineru_backend = getattr(config, 'MINERU_BACKEND', 'pipeline')
            self.mineru_processor = MinerUProcessor(
                output_dir=getattr(config, 'MINERU_OUTPUT_DIR', None),
                backend=mineru_backend
            )
            self.pharma_parser = PharmaPDFParser()
            logger.info(f"MinerU initialized with backend: {mineru_backend}")
        else:
            self.mineru_processor = None
            self.pharma_parser = None
            if self.extraction_method in ('mineru', 'hybrid'):
                logger.warning("MinerU requested but not available. Install with: pip install 'mineru[all]'")
                if self.extraction_method == 'mineru':
                    # Fall back to Gemini if MinerU-only was requested but not available
                    self.extraction_method = 'gemini'
                    self.gemini_client = GeminiClient(api_key=api_key)
                    logger.info("Falling back to Gemini extraction")

        # Progress tracking
        self.progress_file = config.PROGRESS_FILE
        self.processed_count = 0
        self.total_count = 0

        # Batch data for saving
        self.batch_extracted = []
        self.batch_flagged = []

        # Setup logging
        self._setup_logging()

    def _setup_logging(self):
        """Configure logging to file and console."""
        log_file = config.LOG_FOLDER / f"processing_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

        # Create formatter
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

        # File handler
        file_handler = logging.FileHandler(log_file)
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)

        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)

        # Root logger
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.DEBUG)
        root_logger.addHandler(file_handler)
        root_logger.addHandler(console_handler)

    def _save_progress(self, processed_files: List[str]):
        """
        Save progress to file for resume capability.

        Args:
            processed_files: List of processed PDF filenames
        """
        progress_data = {
            'last_updated': datetime.now().isoformat(),
            'processed_files': processed_files
        }

        with open(self.progress_file, 'w') as f:
            json.dump(progress_data, f, indent=2)

    def _load_progress(self) -> List[str]:
        """
        Load previously processed files from progress file.

        Returns:
            List of previously processed PDF filenames
        """
        if self.progress_file.exists():
            try:
                with open(self.progress_file, 'r') as f:
                    data = json.load(f)
                    return data.get('processed_files', [])
            except Exception as e:
                logger.warning(f"Could not load progress file: {e}")

        return []

    def process_single_pdf(self, pdf_path: Path) -> Dict:
        """
        Process a single PDF file and extract data.

        Args:
            pdf_path: Path to the PDF file

        Returns:
            Dictionary with extraction results
        """
        # Route to appropriate method based on extraction method
        if self.extraction_method == 'mineru' and self.mineru_processor:
            return self._process_with_mineru(pdf_path)
        elif self.extraction_method == 'hybrid' and self.mineru_processor:
            return self._process_with_hybrid(pdf_path)
        else:
            return self._process_with_gemini(pdf_path)

    def _process_with_gemini(self, pdf_path: Path) -> Dict:
        """
        Process PDF using Gemini AI for extraction.

        Args:
            pdf_path: Path to the PDF file

        Returns:
            Dictionary with extraction results
        """
        result = {
            'filename': pdf_path.name,
            'status': 'processing',
            'method': 'gemini',
            'credit_note': None,
            'products': [],
            'invoices': [],
            'merged': [],
            'valid': [],
            'flagged': [],
            'errors': []
        }

        try:
            # Step 1: Convert PDF to images
            logger.info(f"Processing (Gemini): {pdf_path.name}")
            images = self.pdf_processor.convert_pdf_to_images(pdf_path)
            logger.info(f"Converted {len(images)} pages")

            # Step 2: Process each page
            credit_note = None
            claim_products = []
            invoice_data = []

            for page_num, image in enumerate(images, 1):
                logger.debug(f"Processing page {page_num}/{len(images)}")

                # Detect page type
                page_info = self.gemini_client.detect_page_type(image)
                page_type = page_info.get('page_type', 'ignore')

                logger.debug(f"Page {page_num}: {page_type} (confidence: {page_info.get('confidence', 'N/A')})")

                # Extract based on page type
                if page_type == 'credit_note' and credit_note is None:
                    cn_data = self.gemini_client.extract_credit_note(image)
                    credit_note = cn_data.get('credit_note_number')
                    result['credit_note'] = credit_note
                    logger.info(f"Found Credit Note: {credit_note}")

                elif page_type == 'claim_letter':
                    cl_data = self.gemini_client.extract_claim_letter(image)
                    products = cl_data.get('products', [])
                    claim_products.extend(products)
                    result['products'] = claim_products
                    logger.info(f"Found {len(products)} products in claim letter")

                elif page_type == 'yeti_invoice':
                    inv_data = self.gemini_client.extract_yeti_invoice(image)
                    invoice_data.append(inv_data)
                    result['invoices'].append(inv_data)
                    logger.info(f"Found invoice {inv_data.get('invoice_number')} with {len(inv_data.get('items', []))} items")

            # Step 3: Match batches
            merged_products = self.validator.match_batches(claim_products, invoice_data)
            result['merged'] = merged_products

            # Step 4: Validate and categorize
            valid_rows, flagged_rows = validate_and_categorize(
                credit_note or "UNKNOWN",
                merged_products,
                self.validator
            )

            result['valid'] = valid_rows
            result['flagged'] = flagged_rows
            result['status'] = 'success'

            logger.info(f"Completed {pdf_path.name}: {len(valid_rows)} valid, {len(flagged_rows)} flagged")

        except Exception as e:
            result['status'] = 'failed'
            result['errors'].append(str(e))
            logger.error(f"Failed to process {pdf_path.name}: {e}")

        return result

    def _process_with_mineru(self, pdf_path: Path) -> Dict:
        """
        Process PDF using MinerU for OCR and text extraction.

        Args:
            pdf_path: Path to the PDF file

        Returns:
            Dictionary with extraction results
        """
        result = {
            'filename': pdf_path.name,
            'status': 'processing',
            'method': 'mineru',
            'credit_note': None,
            'products': [],
            'invoices': [],
            'merged': [],
            'valid': [],
            'flagged': [],
            'errors': []
        }

        try:
            logger.info(f"Processing (MinerU): {pdf_path.name}")

            # Step 1: Extract text using MinerU
            extracted = self.mineru_processor.extract_text_from_pdf(pdf_path)
            markdown_text = extracted.get('markdown', '')

            if not markdown_text:
                raise ValueError("MinerU extracted no text from PDF")

            logger.info(f"Extracted {len(markdown_text)} characters of text")

            # Step 2: Split into pages and classify
            # MinerU markdown typically has page breaks or we process as a whole
            pages = self._split_into_pages(markdown_text)

            credit_note = None
            claim_products = []
            invoice_data = []

            for page_num, page_text in enumerate(pages, 1):
                # Classify page type
                page_type = self.pharma_parser.classify_page(page_text)
                logger.debug(f"Page {page_num}: {page_type}")

                # Extract based on page type
                if page_type == 'credit_note' and credit_note is None:
                    credit_note = self.pharma_parser.extract_credit_note_number(page_text)
                    result['credit_note'] = credit_note
                    logger.info(f"Found Credit Note: {credit_note}")

                elif page_type == 'claim_letter':
                    products = self.pharma_parser.extract_products_from_claim_letter(page_text)
                    claim_products.extend(products)
                    result['products'] = claim_products
                    logger.info(f"Found {len(products)} products in claim letter")

                elif page_type == 'yeti_invoice':
                    inv_data = self.pharma_parser.extract_invoice_items(page_text)
                    invoice_data.append(inv_data)
                    result['invoices'].append(inv_data)
                    logger.info(f"Found invoice {inv_data.get('invoice_number')} with {len(inv_data.get('items', []))} items")

            # Step 3: Match batches
            merged_products = self.validator.match_batches(claim_products, invoice_data)
            result['merged'] = merged_products

            # Step 4: Validate and categorize
            valid_rows, flagged_rows = validate_and_categorize(
                credit_note or "UNKNOWN",
                merged_products,
                self.validator
            )

            result['valid'] = valid_rows
            result['flagged'] = flagged_rows
            result['status'] = 'success'

            logger.info(f"Completed {pdf_path.name}: {len(valid_rows)} valid, {len(flagged_rows)} flagged")

            # Cleanup MinerU temp files
            self.mineru_processor.cleanup(pdf_path.stem)

        except Exception as e:
            result['status'] = 'failed'
            result['errors'].append(str(e))
            logger.error(f"Failed to process {pdf_path.name}: {e}")

        return result

    def _process_with_hybrid(self, pdf_path: Path) -> Dict:
        """
        Process PDF using MinerU for OCR, then Gemini for complex extraction.

        Args:
            pdf_path: Path to the PDF file

        Returns:
            Dictionary with extraction results
        """
        result = {
            'filename': pdf_path.name,
            'status': 'processing',
            'method': 'hybrid',
            'credit_note': None,
            'products': [],
            'invoices': [],
            'merged': [],
            'valid': [],
            'flagged': [],
            'errors': []
        }

        try:
            logger.info(f"Processing (Hybrid): {pdf_path.name}")

            # Step 1: Try MinerU first for text extraction
            try:
                extracted = self.mineru_processor.extract_text_from_pdf(pdf_path)
                markdown_text = extracted.get('markdown', '')

                if markdown_text:
                    logger.info(f"MinerU extracted {len(markdown_text)} characters")

                    # Try to extract structured data from MinerU output
                    pages = self._split_into_pages(markdown_text)
                    credit_note = None
                    claim_products = []
                    invoice_data = []

                    for page_num, page_text in enumerate(pages, 1):
                        page_type = self.pharma_parser.classify_page(page_text)

                        if page_type == 'credit_note' and credit_note is None:
                            credit_note = self.pharma_parser.extract_credit_note_number(page_text)

                        elif page_type == 'claim_letter':
                            products = self.pharma_parser.extract_products_from_claim_letter(page_text)
                            claim_products.extend(products)

                        elif page_type == 'yeti_invoice':
                            inv_data = self.pharma_parser.extract_invoice_items(page_text)
                            invoice_data.append(inv_data)

                    result['credit_note'] = credit_note
                    result['products'] = claim_products
                    result['invoices'] = invoice_data

                    # Cleanup
                    self.mineru_processor.cleanup(pdf_path.stem)

            except Exception as mineru_error:
                logger.warning(f"MinerU extraction failed: {mineru_error}, falling back to Gemini")

            # Step 2: Use Gemini for pages that need better extraction or validation
            use_gemini_validation = getattr(config, 'USE_GEMINI_VALIDATION', True)

            if use_gemini_validation or not result['products']:
                # Convert to images for Gemini
                images = self.pdf_processor.convert_pdf_to_images(pdf_path)

                # If MinerU didn't find products or credit note, use Gemini
                if not result['credit_note'] or not result['products']:
                    logger.info("Using Gemini for missing data extraction")

                    for page_num, image in enumerate(images, 1):
                        page_info = self.gemini_client.detect_page_type(image)
                        page_type = page_info.get('page_type', 'ignore')

                        if page_type == 'credit_note' and not result['credit_note']:
                            cn_data = self.gemini_client.extract_credit_note(image)
                            result['credit_note'] = cn_data.get('credit_note_number')
                            logger.info(f"Gemini found Credit Note: {result['credit_note']}")

                        elif page_type == 'claim_letter' and not result['products']:
                            cl_data = self.gemini_client.extract_claim_letter(image)
                            products = cl_data.get('products', [])
                            result['products'].extend(products)
                            logger.info(f"Gemini found {len(products)} products")

                        elif page_type == 'yeti_invoice':
                            inv_data = self.gemini_client.extract_yeti_invoice(image)
                            # Merge with existing invoice data
                            if inv_data.get('items'):
                                result['invoices'].append(inv_data)
                                logger.info(f"Gemini found invoice {inv_data.get('invoice_number')}")

            # Step 3: Match batches
            merged_products = self.validator.match_batches(result['products'], result['invoices'])
            result['merged'] = merged_products

            # Step 4: Validate and categorize
            valid_rows, flagged_rows = validate_and_categorize(
                result['credit_note'] or "UNKNOWN",
                merged_products,
                self.validator
            )

            result['valid'] = valid_rows
            result['flagged'] = flagged_rows
            result['status'] = 'success'

            logger.info(f"Completed {pdf_path.name}: {len(valid_rows)} valid, {len(flagged_rows)} flagged")

        except Exception as e:
            result['status'] = 'failed'
            result['errors'].append(str(e))
            logger.error(f"Failed to process {pdf_path.name}: {e}")

        return result

    def _split_into_pages(self, text: str) -> List[str]:
        """
        Split extracted text into pages.

        Args:
            text: Full extracted text

        Returns:
            List of page texts
        """
        # MinerU typically uses page breaks or horizontal rules
        # Try different splitting strategies

        # Try splitting by page break markers
        if '\f' in text:  # Form feed character
            pages = text.split('\f')
        elif '---' in text:  # Markdown horizontal rule
            pages = [p.strip() for p in text.split('---') if p.strip()]
        elif '\n\n\n' in text:  # Multiple newlines
            # Group by large gaps
            pages = [p.strip() for p in text.split('\n\n\n') if p.strip()]
        else:
            # Treat as single page
            pages = [text]

        return pages

    def _save_batch_data(self, force: bool = False):
        """
        Save accumulated batch data to Excel.

        Args:
            force: If True, save even if batch is not full
        """
        total_pending = len(self.batch_extracted) + len(self.batch_flagged)

        if total_pending == 0:
            return

        if force or total_pending >= config.BATCH_SAVE_SIZE:
            logger.info(f"Saving batch: {len(self.batch_extracted)} extracted, {len(self.batch_flagged)} flagged")

            if self.batch_extracted:
                self.excel_handler.add_extracted_data(self.batch_extracted)
                self.batch_extracted = []

            if self.batch_flagged:
                self.excel_handler.add_flagged_data(self.batch_flagged)
                self.batch_flagged = []

    def process_all_pdfs(self, callback=None) -> Dict:
        """
        Process all unprocessed PDFs in the input folder.

        Args:
            callback: Optional callback function(current, total, filename, status) for progress updates

        Returns:
            Dictionary with processing summary
        """
        # Get unprocessed PDFs
        pdf_files = get_unprocessed_pdfs()
        self.total_count = len(pdf_files)

        if self.total_count == 0:
            logger.info("No unprocessed PDFs found")
            return {
                'total': 0,
                'processed': 0,
                'failed': 0,
                'message': 'No PDFs to process'
            }

        logger.info(f"Found {self.total_count} unprocessed PDFs")

        # Track results
        processed_files = self._load_progress()
        success_count = 0
        failed_count = 0

        # Process each PDF
        for i, pdf_path in enumerate(tqdm(pdf_files, desc="Processing PDFs")):
            self.processed_count = i + 1

            # Skip already processed
            if pdf_path.name in processed_files:
                logger.info(f"Skipping already processed: {pdf_path.name}")
                continue

            # Progress callback
            if callback:
                callback(
                    current=self.processed_count,
                    total=self.total_count,
                    filename=pdf_path.name,
                    status='processing'
                )

            try:
                # Process the PDF
                result = self.process_single_pdf(pdf_path)

                if result['status'] == 'success':
                    # Add to batch
                    self.batch_extracted.extend(result['valid'])
                    self.batch_flagged.extend(result['flagged'])

                    # Move to processed folder
                    move_pdf(pdf_path, config.PROCESSED_FOLDER)

                    success_count += 1
                    processed_files.append(pdf_path.name)

                    # Save batch periodically
                    self._save_batch_data()

                else:
                    # Move to failed folder
                    move_pdf(pdf_path, config.FAILED_FOLDER)

                    # Log failure
                    error_msg = '; '.join(result['errors']) or 'Unknown error'
                    self.excel_handler.add_failed_pdf(pdf_path.name, error_msg)

                    failed_count += 1

                # Update progress callback
                if callback:
                    callback(
                        current=self.processed_count,
                        total=self.total_count,
                        filename=pdf_path.name,
                        status=result['status']
                    )

            except Exception as e:
                logger.error(f"Unexpected error processing {pdf_path.name}: {e}")
                failed_count += 1

                # Move to failed folder
                try:
                    move_pdf(pdf_path, config.FAILED_FOLDER)
                    self.excel_handler.add_failed_pdf(pdf_path.name, str(e))
                except Exception as move_error:
                    logger.error(f"Could not move failed PDF: {move_error}")

            # Save progress periodically
            self._save_progress(processed_files)

        # Final save
        self._save_batch_data(force=True)

        summary = {
            'total': self.total_count,
            'processed': success_count,
            'failed': failed_count,
            'output_file': str(self.excel_handler.filepath)
        }

        logger.info(f"Processing complete: {success_count}/{self.total_count} successful, {failed_count} failed")

        return summary

    def get_status(self) -> Dict:
        """
        Get current processing status.

        Returns:
            Dictionary with status information
        """
        unprocessed = get_unprocessed_pdfs()
        stats = self.excel_handler.get_statistics()

        return {
            'pending_pdfs': len(unprocessed),
            'processed_count': stats['extracted_count'],
            'flagged_count': stats['flagged_count'],
            'failed_count': stats['failed_count'],
            'output_file': str(self.excel_handler.filepath)
        }


def create_extractor(api_key: str = None, extraction_method: str = None) -> PDFExtractor:
    """
    Create a PDFExtractor instance.

    Args:
        api_key: Optional API key
        extraction_method: 'gemini', 'mineru', or 'hybrid'

    Returns:
        PDFExtractor instance
    """
    return PDFExtractor(api_key=api_key, extraction_method=extraction_method)


# CLI entry point
if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Extract data from pharmaceutical PDFs')
    parser.add_argument('--api-key', help='Gemini API key')
    parser.add_argument('--method', choices=['gemini', 'mineru', 'hybrid'], default=None,
                        help='Extraction method: gemini (AI), mineru (OCR), or hybrid (both)')
    parser.add_argument('--status', action='store_true', help='Show current status')

    args = parser.parse_args()

    extractor = create_extractor(api_key=args.api_key, extraction_method=args.method)

    if args.status:
        status = extractor.get_status()
        print(f"\nStatus:")
        print(f"  Pending PDFs: {status['pending_pdfs']}")
        print(f"  Processed: {status['processed_count']}")
        print(f"  Flagged: {status['flagged_count']}")
        print(f"  Failed: {status['failed_count']}")
        print(f"  Output: {status['output_file']}")
        print(f"\nMinerU Available: {MINERU_AVAILABLE}")
    else:
        print(f"\nUsing extraction method: {extractor.extraction_method}")
        summary = extractor.process_all_pdfs()
        print(f"\nCompleted:")
        print(f"  Total: {summary['total']}")
        print(f"  Processed: {summary['processed']}")
        print(f"  Failed: {summary['failed']}")
        print(f"  Output: {summary['output_file']}")
