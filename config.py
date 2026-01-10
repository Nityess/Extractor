"""
Configuration settings for Pharmaceutical PDF Data Extractor
"""
import os
from pathlib import Path

# Base directory
BASE_DIR = Path(__file__).parent.resolve()

# API Configuration
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "your-api-key-here")
# Model name - leave empty for auto-detection, or specify one of:
# 'gemini-1.5-flash-latest', 'gemini-1.5-flash', 'gemini-1.5-pro-latest', 'gemini-2.0-flash-exp'
GEMINI_MODEL_NAME = os.environ.get("GEMINI_MODEL_NAME", "")

# Folder paths
INPUT_FOLDER = BASE_DIR / "input_pdfs"
OUTPUT_FOLDER = BASE_DIR / "output"
PROCESSED_FOLDER = BASE_DIR / "processed"
FAILED_FOLDER = BASE_DIR / "failed"
LOG_FOLDER = BASE_DIR / "logs"

# Processing settings
BATCH_SAVE_SIZE = 10  # Save to Excel every N PDFs
REQUESTS_PER_MINUTE = 15  # Gemini API rate limit
REQUEST_DELAY = 60 / REQUESTS_PER_MINUTE  # Delay between requests in seconds

# Retry settings
MAX_RETRIES = 3
INITIAL_BACKOFF = 2  # seconds

# Output file
OUTPUT_EXCEL_FILE = OUTPUT_FOLDER / "extracted_data.xlsx"
PROGRESS_FILE = OUTPUT_FOLDER / "progress.json"

# Validation thresholds
MAX_REASONABLE_QTY = 5000  # Flag quantities above this
MIN_CONFIDENCE = "medium"  # Flag if confidence is below this

# PDF processing settings
PDF_DPI = 200  # Resolution for PDF to image conversion

# MinerU settings
# Extraction method: 'gemini' (default), 'mineru', or 'hybrid' (MinerU + Gemini)
EXTRACTION_METHOD = os.environ.get("EXTRACTION_METHOD", "gemini")
# MinerU backend: 'auto', 'pipeline' (CPU only), 'vlm', 'hybrid'
MINERU_BACKEND = os.environ.get("MINERU_BACKEND", "pipeline")
# Whether to use Gemini for validation after MinerU extraction
USE_GEMINI_VALIDATION = os.environ.get("USE_GEMINI_VALIDATION", "true").lower() == "true"
# MinerU temp output directory
MINERU_OUTPUT_DIR = OUTPUT_FOLDER / "mineru_temp"

# Flask settings
FLASK_SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "dev-secret-key-change-in-production")
UPLOAD_ALLOWED_EXTENSIONS = {"pdf"}
MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB max upload size

# Ensure directories exist
for folder in [INPUT_FOLDER, OUTPUT_FOLDER, PROCESSED_FOLDER, FAILED_FOLDER, LOG_FOLDER]:
    folder.mkdir(parents=True, exist_ok=True)
