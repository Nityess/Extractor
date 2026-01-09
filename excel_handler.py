"""
Excel handler module for pharmaceutical PDF extraction.
Manages reading and writing extracted data to Excel files.
"""
import logging
from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime

import pandas as pd
from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl.utils import get_column_letter

import config

logger = logging.getLogger(__name__)


class ExcelHandler:
    """Handles Excel file operations for extracted pharmaceutical data."""

    # Sheet names
    SHEET_EXTRACTED = "Extracted Data"
    SHEET_FLAGGED = "Flagged for Manual Review"
    SHEET_FAILED = "Failed PDFs"

    # Column headers for each sheet
    HEADERS = {
        SHEET_EXTRACTED: [
            'Credit Note', 'Product', 'Invoice Number', 'Batch',
            'Qty', 'MRP', 'PTS', 'Supply Rate'
        ],
        SHEET_FLAGGED: [
            'Credit Note', 'Product', 'Batch', 'Field Values', 'Flag Reason'
        ],
        SHEET_FAILED: [
            'PDF Filename', 'Error Reason'
        ]
    }

    # Styling
    HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    HEADER_FONT = Font(color="FFFFFF", bold=True)
    FLAGGED_FILL = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
    BORDER = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )

    def __init__(self, filepath: Path = None):
        """
        Initialize Excel handler.

        Args:
            filepath: Path to Excel file. Uses config default if not provided.
        """
        self.filepath = filepath or config.OUTPUT_EXCEL_FILE

    def create_or_load_workbook(self) -> Workbook:
        """
        Create new workbook or load existing one.

        Returns:
            openpyxl Workbook object
        """
        if self.filepath.exists():
            try:
                return load_workbook(self.filepath)
            except Exception as e:
                logger.warning(f"Could not load existing workbook: {e}. Creating new one.")

        # Create new workbook with sheets
        wb = Workbook()

        # Rename default sheet to Extracted Data
        ws = wb.active
        ws.title = self.SHEET_EXTRACTED
        self._setup_sheet(ws, self.HEADERS[self.SHEET_EXTRACTED])

        # Create Flagged sheet
        ws_flagged = wb.create_sheet(self.SHEET_FLAGGED)
        self._setup_sheet(ws_flagged, self.HEADERS[self.SHEET_FLAGGED])

        # Create Failed sheet
        ws_failed = wb.create_sheet(self.SHEET_FAILED)
        self._setup_sheet(ws_failed, self.HEADERS[self.SHEET_FAILED])

        return wb

    def _setup_sheet(self, worksheet, headers: List[str]):
        """
        Set up a worksheet with headers and formatting.

        Args:
            worksheet: openpyxl worksheet
            headers: List of column header strings
        """
        # Add headers
        for col, header in enumerate(headers, 1):
            cell = worksheet.cell(row=1, column=col)
            cell.value = header
            cell.fill = self.HEADER_FILL
            cell.font = self.HEADER_FONT
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.border = self.BORDER

        # Set auto filter
        worksheet.auto_filter.ref = worksheet.dimensions

        # Freeze first row
        worksheet.freeze_panes = 'A2'

    def append_rows(self, sheet_name: str, rows: List[Dict]):
        """
        Append rows to a specific sheet.

        Args:
            sheet_name: Name of the sheet
            rows: List of dictionaries with row data
        """
        if not rows:
            return

        wb = self.create_or_load_workbook()
        ws = wb[sheet_name]

        # Get headers from sheet
        headers = self.HEADERS.get(sheet_name, [])

        # Find next empty row
        next_row = ws.max_row + 1

        # If sheet only has header, start from row 2
        if next_row == 1 or (next_row == 2 and ws.cell(row=1, column=1).value in headers):
            next_row = 2

        # Append each row
        for row_data in rows:
            for col, header in enumerate(headers, 1):
                # Map header to row key (handle spaces in headers)
                key = header.replace(' ', '_').lower()
                # Also try original header as key
                value = row_data.get(key) or row_data.get(header) or row_data.get(header.lower().replace(' ', '_'))

                cell = ws.cell(row=next_row, column=col)
                cell.value = value
                cell.border = self.BORDER

                # Highlight flagged rows
                if sheet_name == self.SHEET_FLAGGED:
                    cell.fill = self.FLAGGED_FILL

            next_row += 1

        # Auto-adjust column widths
        self._auto_adjust_columns(ws)

        # Update auto filter
        ws.auto_filter.ref = ws.dimensions

        # Save workbook
        self.save(wb)

    def _auto_adjust_columns(self, worksheet):
        """
        Auto-adjust column widths based on content.

        Args:
            worksheet: openpyxl worksheet
        """
        for column_cells in worksheet.columns:
            max_length = 0
            column = column_cells[0].column_letter

            for cell in column_cells:
                try:
                    if cell.value:
                        cell_length = len(str(cell.value))
                        if cell_length > max_length:
                            max_length = cell_length
                except:
                    pass

            # Add some padding, cap at 50
            adjusted_width = min(max_length + 2, 50)
            worksheet.column_dimensions[column].width = adjusted_width

    def save(self, workbook: Workbook):
        """
        Save workbook to file.

        Args:
            workbook: openpyxl Workbook to save
        """
        try:
            # Ensure output directory exists
            self.filepath.parent.mkdir(parents=True, exist_ok=True)
            workbook.save(self.filepath)
            logger.info(f"Saved Excel file: {self.filepath}")
        except Exception as e:
            logger.error(f"Failed to save Excel file: {e}")
            raise

    def add_extracted_data(self, rows: List[Dict]):
        """
        Add rows to the Extracted Data sheet.

        Args:
            rows: List of extracted data dictionaries
        """
        formatted_rows = []
        for row in rows:
            formatted_rows.append({
                'Credit Note': row.get('credit_note'),
                'Product': row.get('product'),
                'Invoice Number': row.get('invoice_number'),
                'Batch': row.get('batch'),
                'Qty': row.get('qty'),
                'MRP': row.get('mrp'),
                'PTS': row.get('pts'),
                'Supply Rate': row.get('supply_rate')
            })
        self.append_rows(self.SHEET_EXTRACTED, formatted_rows)

    def add_flagged_data(self, rows: List[Dict]):
        """
        Add rows to the Flagged for Manual Review sheet.

        Args:
            rows: List of flagged data dictionaries
        """
        formatted_rows = []
        for row in rows:
            formatted_rows.append({
                'Credit Note': row.get('credit_note'),
                'Product': row.get('product'),
                'Batch': row.get('batch'),
                'Field Values': row.get('field_values'),
                'Flag Reason': row.get('flag_reasons')
            })
        self.append_rows(self.SHEET_FLAGGED, formatted_rows)

    def add_failed_pdf(self, filename: str, error: str):
        """
        Add a failed PDF to the Failed PDFs sheet.

        Args:
            filename: Name of the failed PDF
            error: Error description
        """
        self.append_rows(self.SHEET_FAILED, [{
            'PDF Filename': filename,
            'Error Reason': error
        }])

    def get_statistics(self) -> Dict:
        """
        Get statistics about the current Excel file.

        Returns:
            Dictionary with counts for each sheet
        """
        if not self.filepath.exists():
            return {
                'extracted_count': 0,
                'flagged_count': 0,
                'failed_count': 0
            }

        try:
            wb = load_workbook(self.filepath, read_only=True)

            stats = {}
            for sheet_name, key in [
                (self.SHEET_EXTRACTED, 'extracted_count'),
                (self.SHEET_FLAGGED, 'flagged_count'),
                (self.SHEET_FAILED, 'failed_count')
            ]:
                if sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    # Count rows excluding header
                    stats[key] = max(0, ws.max_row - 1)
                else:
                    stats[key] = 0

            wb.close()
            return stats

        except Exception as e:
            logger.error(f"Failed to get statistics: {e}")
            return {
                'extracted_count': 0,
                'flagged_count': 0,
                'failed_count': 0
            }

    def export_to_dataframe(self, sheet_name: str) -> pd.DataFrame:
        """
        Export a sheet to a pandas DataFrame.

        Args:
            sheet_name: Name of the sheet to export

        Returns:
            pandas DataFrame
        """
        if not self.filepath.exists():
            return pd.DataFrame()

        try:
            return pd.read_excel(self.filepath, sheet_name=sheet_name)
        except Exception as e:
            logger.error(f"Failed to export to DataFrame: {e}")
            return pd.DataFrame()


def create_handler(filepath: Path = None) -> ExcelHandler:
    """
    Create an ExcelHandler instance.

    Args:
        filepath: Optional custom filepath

    Returns:
        ExcelHandler instance
    """
    return ExcelHandler(filepath)
