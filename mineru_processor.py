"""
MinerU-based PDF processor for pharmaceutical document extraction.
Uses MinerU for high-quality OCR and text extraction, then parses
the extracted content for structured data.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import config

logger = logging.getLogger(__name__)

# Check if MinerU is available
MINERU_AVAILABLE = False
try:
    import importlib.util
    if importlib.util.find_spec("magic_pdf") is not None:
        MINERU_AVAILABLE = True
        logger.info("MinerU is available")
except ImportError:
    pass


class MinerUProcessor:
    """Process PDFs using MinerU for OCR and text extraction."""

    def __init__(self, output_dir: Path = None, backend: str = "auto"):
        """
        Initialize MinerU processor.

        Args:
            output_dir: Directory for MinerU output files
            backend: MinerU backend ('auto', 'pipeline', 'vlm', 'hybrid')
        """
        self.output_dir = output_dir or config.OUTPUT_FOLDER / "mineru_temp"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.backend = backend

    def is_available(self) -> bool:
        """Check if MinerU is available."""
        return MINERU_AVAILABLE

    def extract_text_from_pdf(self, pdf_path: Path) -> Dict:
        """
        Extract text from PDF using MinerU.

        Args:
            pdf_path: Path to PDF file

        Returns:
            Dictionary with extracted text per page and metadata
        """
        if not MINERU_AVAILABLE:
            raise RuntimeError("MinerU is not installed. Install with: pip install 'mineru[all]'")

        try:
            # Create temp output directory for this PDF
            pdf_name = pdf_path.stem
            temp_output = self.output_dir / pdf_name
            temp_output.mkdir(parents=True, exist_ok=True)

            # Run MinerU command
            cmd = [
                "mineru",
                "-p", str(pdf_path),
                "-o", str(temp_output),
            ]

            # Add backend option if not auto
            if self.backend != "auto":
                cmd.extend(["-b", self.backend])

            logger.info(f"Running MinerU: {' '.join(cmd)}")
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300  # 5 minute timeout
            )

            if result.returncode != 0:
                logger.error(f"MinerU failed: {result.stderr}")
                raise RuntimeError(f"MinerU extraction failed: {result.stderr}")

            # Read the extracted content
            return self._parse_mineru_output(temp_output, pdf_name)

        except subprocess.TimeoutExpired:
            logger.error("MinerU timed out")
            raise RuntimeError("MinerU extraction timed out")
        except Exception as e:
            logger.error(f"MinerU extraction error: {e}")
            raise

    def _parse_mineru_output(self, output_dir: Path, pdf_name: str) -> Dict:
        """
        Parse MinerU output files.

        Args:
            output_dir: MinerU output directory
            pdf_name: Name of the PDF (without extension)

        Returns:
            Dictionary with extracted content
        """
        result = {
            "markdown": "",
            "pages": [],
            "tables": [],
            "images": []
        }

        # Look for markdown file
        md_files = list(output_dir.rglob("*.md"))
        if md_files:
            md_file = md_files[0]
            result["markdown"] = md_file.read_text(encoding="utf-8")
            logger.info(f"Read markdown from {md_file}")

        # Look for JSON content file (contains structured data)
        json_files = list(output_dir.rglob("*content*.json")) + list(output_dir.rglob("*middle*.json"))
        for json_file in json_files:
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    result["pages"] = data
                elif isinstance(data, dict):
                    if "pages" in data:
                        result["pages"] = data["pages"]
                    if "tables" in data:
                        result["tables"] = data["tables"]
            except json.JSONDecodeError:
                pass

        return result

    def extract_text_with_api(self, pdf_path: Path) -> Dict:
        """
        Alternative extraction using MinerU Python API directly.

        Args:
            pdf_path: Path to PDF file

        Returns:
            Dictionary with extracted content
        """
        if not MINERU_AVAILABLE:
            raise RuntimeError("MinerU is not installed")

        try:
            from magic_pdf.data.data_reader_writer import FileBasedDataWriter, FileBasedDataReader
            from magic_pdf.pipe.UNIPipe import UNIPipe
            from magic_pdf.pipe.OCRPipe import OCRPipe

            # Read PDF bytes
            pdf_bytes = pdf_path.read_bytes()

            # Create output directory
            pdf_name = pdf_path.stem
            temp_output = self.output_dir / pdf_name
            temp_output.mkdir(parents=True, exist_ok=True)

            # Initialize writer
            image_writer = FileBasedDataWriter(str(temp_output / "images"))
            md_writer = FileBasedDataWriter(str(temp_output))

            # Use OCR pipe for scanned documents
            pipe = OCRPipe(pdf_bytes, [], image_writer)
            pipe.pipe_classify()
            pipe.pipe_analyze()
            pipe.pipe_parse()

            # Get markdown
            md_content = pipe.pipe_mk_markdown(str(temp_output / "images"), drop_mode="none")

            return {
                "markdown": md_content,
                "pages": [],
                "tables": []
            }

        except ImportError as e:
            logger.warning(f"MinerU API import error: {e}")
            # Fall back to command line
            return self.extract_text_from_pdf(pdf_path)
        except Exception as e:
            logger.error(f"MinerU API error: {e}")
            raise

    def cleanup(self, pdf_name: str = None):
        """
        Clean up temporary MinerU output files.

        Args:
            pdf_name: Specific PDF to clean up, or None for all
        """
        try:
            if pdf_name:
                target = self.output_dir / pdf_name
                if target.exists():
                    shutil.rmtree(target)
            else:
                if self.output_dir.exists():
                    shutil.rmtree(self.output_dir)
                    self.output_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.warning(f"Cleanup error: {e}")


class PharmaPDFParser:
    """Parse pharmaceutical document content extracted by MinerU."""

    # Regex patterns for extracting data
    PATTERNS = {
        # Credit Note patterns
        "credit_note": [
            r"(?:Credit\s*Note\s*(?:No\.?|Number)?:?\s*)([A-Z]{2,4}\d{6,10})",
            r"(GACR\d{6,10})",
            r"(?:CN\s*No\.?:?\s*)([A-Z0-9]+)",
        ],
        # Invoice patterns
        "invoice_number": [
            r"(?:Invoice\s*(?:No\.?|Number)?:?\s*)([A-Z]{2,4}\d{6,10})",
            r"((?:FASR|GASR)\d{6,10})",
            r"(?:Inv\.?\s*No\.?:?\s*)([A-Z0-9]+)",
        ],
        # Batch patterns
        "batch": [
            r"(?:Batch\s*(?:No\.?|Number)?:?\s*)([A-Z0-9]{4,12})",
            r"\b([A-Z]{1,3}\d{4,8}[A-Z]?)\b",
        ],
        # Quantity patterns
        "qty": [
            r"(?:Qty\.?|Quantity):?\s*(\d+)",
            r"\b(\d{1,4})\s*(?:Nos?\.?|Units?|Pcs?\.?)",
        ],
        # Price patterns (MRP, PTS, Supply Rate)
        "mrp": [
            r"(?:MRP|M\.R\.P\.?):?\s*(?:Rs\.?|NRS\.?)?\s*([\d,]+\.?\d*)",
            r"MRP\s*[:=]?\s*([\d,]+\.?\d*)",
        ],
        "pts": [
            r"(?:PTS|P\.T\.S\.?)\s*(?:NC)?:?\s*(?:Rs\.?|NRS\.?)?\s*([\d,]+\.?\d*)",
            r"PTS\s*[:=]?\s*([\d,]+\.?\d*)",
        ],
        "supply_rate": [
            r"(?:Supply\s*Rate|SR):?\s*(?:Rs\.?|NRS\.?)?\s*([\d,]+\.?\d*)",
            r"Supply\s*Rate\s*[:=]?\s*([\d,]+\.?\d*)",
        ],
    }

    def __init__(self):
        """Initialize the parser."""
        pass

    def classify_page(self, text: str) -> str:
        """
        Classify a page based on its text content.

        Args:
            text: Page text content

        Returns:
            Page type: 'credit_note', 'claim_letter', 'yeti_invoice', or 'ignore'
        """
        text_upper = text.upper()

        # Check for Credit Note
        if "CREDIT NOTE" in text_upper or re.search(r"GACR\d+", text_upper):
            return "credit_note"

        # Check for Claim Letter
        if ("CLAIMS SETTLEMENT" in text_upper or
            ("SUPPLY RATE" in text_upper and "PRODUCT" in text_upper) or
            "CLAIM LETTER" in text_upper):
            return "claim_letter"

        # Check for YETI PHARMACHEM Invoice
        if ("PHARMACHEM DISTRIBUTORS" in text_upper or
            "YETI PHARMACHEM" in text_upper):
            # Make sure it's not Medicine Centre (IASR series)
            if "MEDICINE CENTRE" not in text_upper and "IASR" not in text_upper:
                if re.search(r"(FASR|GASR)\d+", text_upper):
                    return "yeti_invoice"
                return "yeti_invoice"

        # Check for Medicine Centre (to ignore)
        if "MEDICINE CENTRE" in text_upper or re.search(r"IASR\d+", text_upper):
            return "ignore"

        return "ignore"

    def extract_credit_note_number(self, text: str) -> Optional[str]:
        """
        Extract credit note number from text.

        Args:
            text: Text content

        Returns:
            Credit note number or None
        """
        for pattern in self.PATTERNS["credit_note"]:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return None

    def extract_invoice_number(self, text: str) -> Optional[str]:
        """
        Extract invoice number from text.

        Args:
            text: Text content

        Returns:
            Invoice number or None
        """
        for pattern in self.PATTERNS["invoice_number"]:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return None

    def extract_table_data(self, text: str) -> List[Dict]:
        """
        Extract table data from markdown text.

        Args:
            text: Markdown text with tables

        Returns:
            List of dictionaries with extracted row data
        """
        rows = []

        # Look for markdown tables
        table_pattern = r'\|(.+)\|'
        lines = text.split('\n')

        headers = []
        in_table = False

        for line in lines:
            line = line.strip()

            # Check for table row
            if line.startswith('|') and line.endswith('|'):
                cells = [c.strip() for c in line.split('|')[1:-1]]

                # Skip separator rows
                if all(re.match(r'^[-:]+$', c) for c in cells):
                    continue

                if not in_table:
                    # First row is headers
                    headers = [self._normalize_header(h) for h in cells]
                    in_table = True
                else:
                    # Data row
                    row = {}
                    for i, cell in enumerate(cells):
                        if i < len(headers):
                            row[headers[i]] = cell
                    if row:
                        rows.append(row)
            else:
                in_table = False
                headers = []

        return rows

    def _normalize_header(self, header: str) -> str:
        """Normalize table header to standard field names."""
        header_lower = header.lower().strip()

        mappings = {
            'product': ['product', 'item', 'description', 'medicine', 'drug'],
            'batch': ['batch', 'batch no', 'batch number', 'b.no', 'bno'],
            'qty': ['qty', 'quantity', 'qnty', 'nos'],
            'mrp': ['mrp', 'm.r.p', 'maximum retail price'],
            'pts': ['pts', 'p.t.s', 'pts nc', 'price to stockist'],
            'supply_rate': ['supply rate', 'sr', 's.r', 'rate'],
            'invoice_number': ['invoice', 'inv no', 'invoice number', 'inv.no'],
        }

        for field, variants in mappings.items():
            for variant in variants:
                if variant in header_lower:
                    return field

        return header_lower.replace(' ', '_')

    def extract_products_from_claim_letter(self, text: str) -> List[Dict]:
        """
        Extract product data from claim letter text.

        Args:
            text: Claim letter text content

        Returns:
            List of product dictionaries
        """
        products = []

        # Try to extract from tables first
        table_data = self.extract_table_data(text)
        if table_data:
            for row in table_data:
                product = {
                    'product': row.get('product', ''),
                    'batch': row.get('batch', ''),
                    'qty': self._parse_number(row.get('qty', '')),
                    'pts': self._parse_number(row.get('pts', '')),
                    'supply_rate': self._parse_number(row.get('supply_rate', '')),
                    'confidence': 'high'
                }
                if product['product'] or product['batch']:
                    products.append(product)

        # If no tables found, try regex extraction
        if not products:
            products = self._extract_products_by_regex(text)

        return products

    def extract_invoice_items(self, text: str) -> Dict:
        """
        Extract items from YETI PHARMACHEM invoice.

        Args:
            text: Invoice text content

        Returns:
            Dictionary with invoice_number and items list
        """
        result = {
            'invoice_number': self.extract_invoice_number(text),
            'items': []
        }

        # Try table extraction first
        table_data = self.extract_table_data(text)
        if table_data:
            for row in table_data:
                item = {
                    'batch': row.get('batch', ''),
                    'mrp': self._parse_number(row.get('mrp', '')),
                    'confidence': 'high'
                }
                if item['batch']:
                    result['items'].append(item)

        # If no tables, try regex
        if not result['items']:
            result['items'] = self._extract_invoice_items_by_regex(text)

        return result

    def _extract_products_by_regex(self, text: str) -> List[Dict]:
        """Extract products using regex patterns."""
        products = []

        # Look for batch numbers and try to find associated data
        batch_matches = list(re.finditer(r'\b([A-Z]{1,3}\d{4,8}[A-Z]?)\b', text))

        for match in batch_matches:
            batch = match.group(1)
            # Get context around the batch number
            start = max(0, match.start() - 200)
            end = min(len(text), match.end() + 200)
            context = text[start:end]

            product = {
                'product': self._extract_nearby_product_name(context),
                'batch': batch,
                'qty': self._extract_number_after_pattern(context, r'(?:qty|quantity):?\s*'),
                'pts': self._extract_number_after_pattern(context, r'(?:pts|p\.t\.s):?\s*'),
                'supply_rate': self._extract_number_after_pattern(context, r'(?:supply\s*rate|sr):?\s*'),
                'confidence': 'medium'
            }
            products.append(product)

        return products

    def _extract_invoice_items_by_regex(self, text: str) -> List[Dict]:
        """Extract invoice items using regex patterns."""
        items = []

        # Look for batch numbers with nearby MRP
        batch_matches = list(re.finditer(r'\b([A-Z]{1,3}\d{4,8}[A-Z]?)\b', text))

        for match in batch_matches:
            batch = match.group(1)
            # Get context around the batch number
            start = max(0, match.start() - 100)
            end = min(len(text), match.end() + 100)
            context = text[start:end]

            mrp = self._extract_number_after_pattern(context, r'(?:mrp|m\.r\.p):?\s*')

            if mrp:
                items.append({
                    'batch': batch,
                    'mrp': mrp,
                    'confidence': 'medium'
                })

        return items

    def _extract_nearby_product_name(self, context: str) -> str:
        """Extract product name from context."""
        # Look for common pharmaceutical product patterns
        patterns = [
            r'([A-Z][A-Z\s\d]+(?:TAB|CAP|INJ|SYP|SUSP|RC|FC|MD|XR)[\w\s]*)',
            r'([A-Z][A-Z\s]+\d+\s*(?:MG|ML|MCG))',
        ]
        for pattern in patterns:
            match = re.search(pattern, context)
            if match:
                return match.group(1).strip()
        return ''

    def _extract_number_after_pattern(self, text: str, pattern: str) -> Optional[float]:
        """Extract a number following a pattern."""
        full_pattern = pattern + r'(?:Rs\.?|NRS\.?)?\s*([\d,]+\.?\d*)'
        match = re.search(full_pattern, text, re.IGNORECASE)
        if match:
            return self._parse_number(match.group(1))
        return None

    def _parse_number(self, value: str) -> Optional[float]:
        """Parse a number from string, handling commas."""
        if not value:
            return None
        try:
            # Remove commas and parse
            cleaned = str(value).replace(',', '').strip()
            if cleaned:
                return float(cleaned)
        except (ValueError, TypeError):
            pass
        return None


def create_mineru_processor(output_dir: Path = None, backend: str = "auto") -> MinerUProcessor:
    """
    Create a MinerU processor instance.

    Args:
        output_dir: Output directory for MinerU files
        backend: MinerU backend to use

    Returns:
        MinerUProcessor instance
    """
    return MinerUProcessor(output_dir=output_dir, backend=backend)


def create_pharma_parser() -> PharmaPDFParser:
    """
    Create a pharmaceutical PDF parser instance.

    Returns:
        PharmaPDFParser instance
    """
    return PharmaPDFParser()
