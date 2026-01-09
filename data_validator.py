"""
Data validation module for pharmaceutical PDF extraction.
Validates extracted data and flags items for manual review.
"""
import logging
import re
from typing import Dict, List, Tuple, Optional

import config

logger = logging.getLogger(__name__)


class DataValidator:
    """Validates extracted pharmaceutical data and flags issues."""

    # Common OCR errors to check for
    OCR_SUBSTITUTIONS = {
        'O': '0',  # Letter O instead of zero
        '0': 'O',  # Zero instead of letter O
        'l': '1',  # Lowercase L instead of one
        '1': 'l',  # One instead of lowercase L
        'I': '1',  # Capital I instead of one
        'S': '5',  # S instead of 5
        'B': '8',  # B instead of 8
    }

    def __init__(self, max_qty: int = None):
        self.max_qty = max_qty or config.MAX_REASONABLE_QTY

    def validate_row(self, row: Dict) -> List[str]:
        """
        Validate a single data row and return list of flag reasons.

        Args:
            row: Dictionary containing extracted data row

        Returns:
            List of flag reasons (empty if row is valid)
        """
        flags = []

        # Check if batch was found in invoices
        if not row.get('invoice_number'):
            flags.append("Batch not found in YETI PHARMACHEM invoices")

        # Check price logic - MRP should be >= Supply Rate
        mrp = row.get('mrp')
        supply_rate = row.get('supply_rate')
        if mrp is not None and supply_rate is not None:
            try:
                mrp_float = float(mrp)
                sr_float = float(supply_rate)
                if mrp_float < sr_float:
                    flags.append(f"MRP ({mrp_float}) < Supply Rate ({sr_float})")
            except (ValueError, TypeError):
                flags.append("Invalid price values")

        # Check for missing required fields
        required_fields = ['product', 'batch', 'qty', 'mrp', 'pts', 'supply_rate']
        for field in required_fields:
            value = row.get(field)
            if value is None or value == '':
                flags.append(f"Missing required field: {field}")

        # Check for unusual quantity
        qty = row.get('qty')
        if qty is not None:
            try:
                qty_int = int(qty)
                if qty_int > self.max_qty:
                    flags.append(f"Verify: High quantity ({qty_int} > {self.max_qty})")
                if qty_int <= 0:
                    flags.append(f"Invalid quantity: {qty_int}")
            except (ValueError, TypeError):
                flags.append(f"Invalid quantity format: {qty}")

        # Check confidence level
        confidence = row.get('confidence', 'high')
        if confidence == 'low':
            flags.append("Low confidence extraction")
        elif confidence == 'medium':
            flags.append("Medium confidence - verify manually")

        # Check for suspicious batch numbers (possible OCR errors)
        batch = row.get('batch', '')
        if batch:
            batch_flags = self._check_batch_ocr(batch)
            flags.extend(batch_flags)

        return flags

    def _check_batch_ocr(self, batch: str) -> List[str]:
        """
        Check batch number for potential OCR errors.

        Args:
            batch: Batch number string

        Returns:
            List of OCR-related flags
        """
        flags = []

        # Check for mixed letter O and number 0 patterns that look suspicious
        # E.g., "4SA112O" might be "4SA1120"
        if re.search(r'[0-9]+[O][0-9]*$', batch) or re.search(r'^[0-9]*[O][0-9]+', batch):
            flags.append(f"Verify batch '{batch}': possible letter O instead of zero")

        # Check for lowercase L that might be number 1
        if 'l' in batch and re.search(r'[0-9]l|l[0-9]', batch):
            flags.append(f"Verify batch '{batch}': possible lowercase L instead of 1")

        return flags

    def match_batches(self, claim_products: List[Dict], invoice_data: List[Dict]) -> List[Dict]:
        """
        Match batch numbers between claim letter products and YETI invoices.

        Args:
            claim_products: List of products from claim letter
            invoice_data: List of invoice data from YETI invoices

        Returns:
            List of merged product data with matched invoice info
        """
        # Build a lookup table of batch -> invoice data
        batch_lookup = {}
        for invoice in invoice_data:
            invoice_number = invoice.get('invoice_number')
            for item in invoice.get('items', []):
                batch = item.get('batch', '').strip().upper()
                if batch:
                    # Store invoice number and MRP for this batch
                    batch_lookup[batch] = {
                        'invoice_number': invoice_number,
                        'mrp': item.get('mrp'),
                        'invoice_confidence': item.get('confidence', 'high')
                    }

        # Match each claim product with invoice data
        merged_products = []
        for product in claim_products:
            batch = product.get('batch', '').strip().upper()

            merged = {
                'product': product.get('product'),
                'batch': product.get('batch'),
                'qty': product.get('qty'),
                'pts': product.get('pts'),
                'supply_rate': product.get('supply_rate'),
                'confidence': product.get('confidence', 'high')
            }

            # Try exact match first
            if batch in batch_lookup:
                merged['invoice_number'] = batch_lookup[batch]['invoice_number']
                merged['mrp'] = batch_lookup[batch]['mrp']
                # Use lower confidence if invoice had lower confidence
                if batch_lookup[batch].get('invoice_confidence') == 'low':
                    merged['confidence'] = 'low'
                elif batch_lookup[batch].get('invoice_confidence') == 'medium' and merged['confidence'] == 'high':
                    merged['confidence'] = 'medium'
            else:
                # Try fuzzy match with common OCR substitutions
                matched_batch = self._fuzzy_batch_match(batch, batch_lookup.keys())
                if matched_batch:
                    merged['invoice_number'] = batch_lookup[matched_batch]['invoice_number']
                    merged['mrp'] = batch_lookup[matched_batch]['mrp']
                    merged['confidence'] = 'medium'  # Lower confidence for fuzzy match
                    merged['fuzzy_match'] = f"Matched '{batch}' to '{matched_batch}'"
                else:
                    merged['invoice_number'] = None
                    merged['mrp'] = None

            merged_products.append(merged)

        return merged_products

    def _fuzzy_batch_match(self, batch: str, candidates: List[str]) -> Optional[str]:
        """
        Try to fuzzy match a batch number accounting for common OCR errors.

        Args:
            batch: Batch number to match
            candidates: List of candidate batch numbers

        Returns:
            Matched batch number or None if no match found
        """
        # Generate variants with common OCR substitutions
        variants = self._generate_ocr_variants(batch)

        for variant in variants:
            if variant in candidates:
                return variant

        return None

    def _generate_ocr_variants(self, text: str) -> List[str]:
        """
        Generate possible OCR variant spellings of a string.

        Args:
            text: Original text

        Returns:
            List of possible variants including original
        """
        variants = [text]

        for i, char in enumerate(text):
            if char in self.OCR_SUBSTITUTIONS:
                new_text = text[:i] + self.OCR_SUBSTITUTIONS[char] + text[i+1:]
                variants.append(new_text)

        return variants


def validate_and_categorize(
    credit_note: str,
    merged_products: List[Dict],
    validator: DataValidator = None
) -> Tuple[List[Dict], List[Dict]]:
    """
    Validate merged products and categorize into valid/flagged.

    Args:
        credit_note: Credit note number
        merged_products: List of merged product data
        validator: DataValidator instance (creates new one if not provided)

    Returns:
        Tuple of (valid_rows, flagged_rows)
    """
    if validator is None:
        validator = DataValidator()

    valid_rows = []
    flagged_rows = []

    for product in merged_products:
        # Add credit note to each row
        row = {
            'credit_note': credit_note,
            **product
        }

        # Validate and get flags
        flags = validator.validate_row(row)

        if flags:
            # Add to flagged with reasons
            row['flag_reasons'] = '; '.join(flags)
            # Create field values summary for review
            row['field_values'] = f"Invoice: {row.get('invoice_number')}, MRP: {row.get('mrp')}, PTS: {row.get('pts')}, Supply Rate: {row.get('supply_rate')}"
            flagged_rows.append(row)
        else:
            valid_rows.append(row)

    return valid_rows, flagged_rows


def format_for_excel(row: Dict, sheet_type: str) -> Dict:
    """
    Format a row for Excel output based on sheet type.

    Args:
        row: Data row dictionary
        sheet_type: 'extracted', 'flagged', or 'failed'

    Returns:
        Formatted dictionary for Excel
    """
    if sheet_type == 'extracted':
        return {
            'Credit Note': row.get('credit_note'),
            'Product': row.get('product'),
            'Invoice Number': row.get('invoice_number'),
            'Batch': row.get('batch'),
            'Qty': row.get('qty'),
            'MRP': row.get('mrp'),
            'PTS': row.get('pts'),
            'Supply Rate': row.get('supply_rate')
        }
    elif sheet_type == 'flagged':
        return {
            'Credit Note': row.get('credit_note'),
            'Product': row.get('product'),
            'Batch': row.get('batch'),
            'Field Values': row.get('field_values'),
            'Flag Reason': row.get('flag_reasons')
        }
    elif sheet_type == 'failed':
        return {
            'PDF Filename': row.get('filename'),
            'Error Reason': row.get('error')
        }
    else:
        return row
