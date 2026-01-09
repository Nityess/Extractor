# Pharmaceutical PDF Data Extractor

A Python application that extracts specific data from pharmaceutical claim PDFs using Google Gemini 1.5 Pro Vision API. The system processes scanned PDFs containing credit notes, claim letters, and invoices from YETI PHARMACHEM DISTRIBUTORS PVT. LTD.

## Features

- **Automated PDF Processing**: Batch process multiple PDFs with automatic page type detection
- **AI-Powered Extraction**: Uses Google Gemini Vision API for accurate OCR and data extraction
- **Smart Batch Matching**: Matches batch numbers between claim letters and invoices
- **Data Validation**: Flags suspicious data for manual review
- **Auto-Resume**: Continue processing from where you stopped
- **Web Interface**: User-friendly dashboard for uploading, monitoring, and downloading results
- **Excel Output**: Organized output with separate sheets for extracted, flagged, and failed data

## Installation

### Prerequisites

- Python 3.9 or higher
- Poppler (for PDF to image conversion)

### Install Poppler

**Ubuntu/Debian:**
```bash
sudo apt-get install poppler-utils
```

**macOS:**
```bash
brew install poppler
```

**Windows:**
Download from [poppler releases](https://github.com/osber/poppler-windows/releases) and add to PATH.

### Install Python Dependencies

```bash
pip install -r requirements.txt
```

## Configuration

### Set API Key

**Option 1: Environment Variable (Recommended)**
```bash
export GEMINI_API_KEY="your-api-key-here"
```

**Option 2: Settings Page**
Enter your API key in the web interface Settings page.

**Option 3: Config File**
Edit `config.py` and set `GEMINI_API_KEY`.

### Get Your API Key

1. Go to [Google AI Studio](https://makersuite.google.com/app/apikey)
2. Sign in with your Google account
3. Click "Create API Key"
4. Copy the key

## Usage

### Web Interface

1. Start the web server:
```bash
python app.py
```

2. Open http://localhost:5000 in your browser

3. Upload PDF files via the Upload page

4. Go to Dashboard and click "Start Processing"

5. Download the Excel file when complete

### Command Line

```bash
# Process all PDFs in input_pdfs folder
python extractor.py

# Check current status
python extractor.py --status

# Specify API key
python extractor.py --api-key YOUR_API_KEY
```

## Folder Structure

```
project/
├── input_pdfs/          # Place PDFs here for processing
├── processed/           # Successfully processed PDFs
├── failed/              # PDFs that failed processing
├── output/
│   └── extracted_data.xlsx
├── logs/
│   └── processing_*.log
├── static/              # Web assets (CSS, JS)
├── templates/           # HTML templates
├── config.py            # Configuration settings
├── extractor.py         # Main extraction script
├── pdf_processor.py     # PDF handling functions
├── gemini_client.py     # Gemini API functions
├── data_validator.py    # Validation and flagging
├── excel_handler.py     # Excel operations
├── app.py               # Flask web application
└── requirements.txt
```

## Output Format

### Sheet 1: Extracted Data
| Credit Note | Product | Invoice Number | Batch | Qty | MRP | PTS | Supply Rate |
|-------------|---------|----------------|-------|-----|-----|-----|-------------|
| GACR0000808 | SEROFLO 250 RC | FASR0007491 | 4SA1128 | 100 | 521.69 | 657.34 | 594 |

### Sheet 2: Flagged for Manual Review
| Credit Note | Product | Batch | Field Values | Flag Reason |
|-------------|---------|-------|--------------|-------------|
| GACR0000808 | PRODUCT X | ABC123 | Invoice: None, MRP: None | Batch not found in invoices |

### Sheet 3: Failed PDFs
| PDF Filename | Error Reason |
|--------------|--------------|
| document.pdf | PDF conversion failed |

## Flagging Rules

Data is flagged for manual review if:
- Batch from Claim Letter not found in YETI PHARMACHEM invoices
- MRP < Supply Rate (price logic error)
- Missing required fields
- Quantity > 5000 (unusual)
- Low confidence extraction
- Suspected OCR errors (e.g., O vs 0)

## API Rate Limits

The application respects Gemini API rate limits:
- Default: 15 requests per minute
- Auto-retry with exponential backoff on rate limit errors
- Configurable in `config.py`

## Troubleshooting

### "No module named 'pdf2image'"
```bash
pip install pdf2image
```

### "Unable to get page count. Poppler not installed?"
Install Poppler (see Prerequisites above).

### "API key not valid"
- Check that your API key is correct
- Ensure the key has access to Gemini 1.5 Pro
- Try generating a new key

### "Rate limit exceeded"
The application automatically handles rate limits, but you can:
- Reduce `REQUESTS_PER_MINUTE` in config.py
- Wait a few minutes before retrying

### "PDF conversion failed"
- Ensure the PDF is not corrupted
- Check that Poppler is installed correctly
- Try opening the PDF in a PDF reader first

### Processing stopped unexpectedly
The application auto-saves progress. Simply restart to continue from where it stopped.

## Development

### Running in Debug Mode
```bash
FLASK_DEBUG=1 python app.py
```

### Running Tests
```bash
python -m pytest tests/
```

## License

MIT License

## Support

For issues and feature requests, please create an issue on the repository.
