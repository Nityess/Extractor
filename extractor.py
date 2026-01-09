"""
Main extraction module for pharmaceutical PDF data extraction.
Orchestrates the PDF processing, data extraction, and validation pipeline.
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

logger = logging.getLogger(__name__)


class PDFExtractor:
    """Main class for extracting data from pharmaceutical PDFs."""

    def __init__(self, api_key: str = None):
        """
        Initialize the PDF extractor.

        Args:
            api_key: Gemini API key (uses config if not provided)
        """
        self.pdf_processor = PDFProcessor()
        self.gemini_client = GeminiClient(api_key=api_key)
        self.validator = DataValidator()
        self.excel_handler = ExcelHandler()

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
        result = {
            'filename': pdf_path.name,
            'status': 'processing',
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
            logger.info(f"Processing: {pdf_path.name}")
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


def create_extractor(api_key: str = None) -> PDFExtractor:
    """
    Create a PDFExtractor instance.

    Args:
        api_key: Optional API key

    Returns:
        PDFExtractor instance
    """
    return PDFExtractor(api_key=api_key)


# CLI entry point
if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Extract data from pharmaceutical PDFs')
    parser.add_argument('--api-key', help='Gemini API key')
    parser.add_argument('--status', action='store_true', help='Show current status')

    args = parser.parse_args()

    extractor = create_extractor(api_key=args.api_key)

    if args.status:
        status = extractor.get_status()
        print(f"\nStatus:")
        print(f"  Pending PDFs: {status['pending_pdfs']}")
        print(f"  Processed: {status['processed_count']}")
        print(f"  Flagged: {status['flagged_count']}")
        print(f"  Failed: {status['failed_count']}")
        print(f"  Output: {status['output_file']}")
    else:
        summary = extractor.process_all_pdfs()
        print(f"\nCompleted:")
        print(f"  Total: {summary['total']}")
        print(f"  Processed: {summary['processed']}")
        print(f"  Failed: {summary['failed']}")
        print(f"  Output: {summary['output_file']}")
