"""
PDF processing module for converting PDFs to images and detecting page types.
"""
import logging
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from pdf2image import convert_from_path
from PIL import Image
import io
import base64

import config

logger = logging.getLogger(__name__)


class PDFProcessor:
    """Handles PDF to image conversion and page classification."""

    def __init__(self, dpi: int = None):
        self.dpi = dpi or config.PDF_DPI

    def convert_pdf_to_images(self, pdf_path: Path) -> List[Image.Image]:
        """
        Convert a PDF file to a list of PIL Image objects.

        Args:
            pdf_path: Path to the PDF file

        Returns:
            List of PIL Image objects, one per page

        Raises:
            Exception: If PDF conversion fails
        """
        try:
            logger.info(f"Converting PDF to images: {pdf_path}")
            images = convert_from_path(
                str(pdf_path),
                dpi=self.dpi,
                fmt='jpeg'
            )
            logger.info(f"Successfully converted {len(images)} pages from {pdf_path.name}")
            return images
        except Exception as e:
            logger.error(f"Failed to convert PDF {pdf_path}: {e}")
            raise

    def image_to_base64(self, image: Image.Image, format: str = "JPEG") -> str:
        """
        Convert a PIL Image to base64 string for API transmission.

        Args:
            image: PIL Image object
            format: Image format (JPEG, PNG, etc.)

        Returns:
            Base64 encoded string of the image
        """
        buffer = io.BytesIO()
        image.save(buffer, format=format)
        buffer.seek(0)
        return base64.b64encode(buffer.read()).decode('utf-8')

    def get_image_bytes(self, image: Image.Image, format: str = "JPEG") -> bytes:
        """
        Get raw bytes of a PIL Image.

        Args:
            image: PIL Image object
            format: Image format

        Returns:
            Bytes of the image
        """
        buffer = io.BytesIO()
        image.save(buffer, format=format)
        buffer.seek(0)
        return buffer.read()

    def classify_page(self, page_text: str) -> str:
        """
        Classify a page based on its text content.

        Args:
            page_text: OCR text from the page

        Returns:
            Page type: 'credit_note', 'claim_letter', 'yeti_invoice', or 'ignore'
        """
        text_upper = page_text.upper()

        # Check for Credit Note
        if "CREDIT NOTE" in text_upper:
            return "credit_note"

        # Check for Claim Letter
        if "CLAIMS SETTLEMENT" in text_upper or (
            "SUPPLY RATE" in text_upper and "PRODUCT" in text_upper
        ):
            return "claim_letter"

        # Check for YETI PHARMACHEM Invoice
        if "PHARMACHEM DISTRIBUTORS PVT. LTD." in text_upper or (
            "PHARMACHEM" in text_upper and ("FASR" in text_upper or "GASR" in text_upper)
        ):
            # Make sure it's not Medicine Centre (IASR series)
            if "MEDICINE CENTRE" not in text_upper:
                return "yeti_invoice"

        return "ignore"

    def get_page_info(self, pdf_path: Path) -> Dict:
        """
        Get information about a PDF including page count.

        Args:
            pdf_path: Path to the PDF file

        Returns:
            Dictionary with PDF information
        """
        try:
            from pdf2image.pdf2image import pdfinfo_from_path
            info = pdfinfo_from_path(str(pdf_path))
            return {
                "filename": pdf_path.name,
                "pages": info.get("Pages", 0),
                "path": str(pdf_path)
            }
        except Exception as e:
            logger.error(f"Failed to get PDF info for {pdf_path}: {e}")
            return {
                "filename": pdf_path.name,
                "pages": 0,
                "path": str(pdf_path),
                "error": str(e)
            }


def get_unprocessed_pdfs(input_folder: Path = None, processed_folder: Path = None) -> List[Path]:
    """
    Get list of PDFs that haven't been processed yet.

    Args:
        input_folder: Folder containing input PDFs
        processed_folder: Folder containing processed PDFs

    Returns:
        List of Path objects for unprocessed PDFs
    """
    input_folder = input_folder or config.INPUT_FOLDER
    processed_folder = processed_folder or config.PROCESSED_FOLDER

    # Get all PDFs in input folder
    input_pdfs = set(p.name for p in input_folder.glob("*.pdf"))

    # Get already processed PDFs
    processed_pdfs = set(p.name for p in processed_folder.glob("*.pdf"))

    # Return unprocessed PDFs
    unprocessed = input_pdfs - processed_pdfs

    return sorted([input_folder / name for name in unprocessed])


def move_pdf(pdf_path: Path, destination_folder: Path) -> Path:
    """
    Move a PDF to a destination folder.

    Args:
        pdf_path: Path to the PDF file
        destination_folder: Destination folder

    Returns:
        New path of the moved PDF
    """
    import shutil

    destination_folder.mkdir(parents=True, exist_ok=True)
    destination = destination_folder / pdf_path.name

    # Handle duplicate filenames
    counter = 1
    while destination.exists():
        stem = pdf_path.stem
        suffix = pdf_path.suffix
        destination = destination_folder / f"{stem}_{counter}{suffix}"
        counter += 1

    shutil.move(str(pdf_path), str(destination))
    logger.info(f"Moved {pdf_path.name} to {destination_folder.name}/")

    return destination
