"""
Flask web application for Pharmaceutical PDF Data Extractor.
Provides a web interface for uploading PDFs, monitoring processing, and downloading results.
"""
import os
import json
import threading
import queue
from pathlib import Path
from datetime import datetime
from werkzeug.utils import secure_filename

from flask import (
    Flask, render_template, request, jsonify, send_file,
    redirect, url_for, flash, Response, stream_with_context
)
from flask_socketio import SocketIO, emit

import config
from pdf_processor import get_unprocessed_pdfs, PDFProcessor
from gemini_client import GeminiClient
from data_validator import DataValidator
from excel_handler import ExcelHandler
from extractor import PDFExtractor, MINERU_AVAILABLE

# Initialize Flask app
app = Flask(__name__)
app.config['SECRET_KEY'] = config.FLASK_SECRET_KEY
app.config['MAX_CONTENT_LENGTH'] = config.MAX_CONTENT_LENGTH

# Initialize SocketIO for real-time updates
socketio = SocketIO(app, cors_allowed_origins="*")

# Global state for processing
processing_state = {
    'is_processing': False,
    'current_pdf': None,
    'progress': {
        'current': 0,
        'total': 0,
        'percentage': 0
    },
    'results': {
        'processed': 0,
        'failed': 0,
        'flagged': 0
    },
    'logs': []
}

# Lock for thread safety
state_lock = threading.Lock()


def allowed_file(filename):
    """Check if file has allowed extension."""
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in config.UPLOAD_ALLOWED_EXTENSIONS


def add_log(message, level='info'):
    """Add a log message to the state."""
    with state_lock:
        log_entry = {
            'timestamp': datetime.now().strftime('%H:%M:%S'),
            'level': level,
            'message': message
        }
        processing_state['logs'].append(log_entry)
        # Keep only last 100 logs
        if len(processing_state['logs']) > 100:
            processing_state['logs'] = processing_state['logs'][-100:]

    # Emit to connected clients
    socketio.emit('log', log_entry)


def progress_callback(current, total, filename, status):
    """Callback for processing progress updates."""
    with state_lock:
        processing_state['current_pdf'] = filename
        processing_state['progress'] = {
            'current': current,
            'total': total,
            'percentage': round((current / total) * 100) if total > 0 else 0
        }

        if status == 'success':
            processing_state['results']['processed'] += 1
        elif status == 'failed':
            processing_state['results']['failed'] += 1

    # Emit progress update
    socketio.emit('progress', {
        'current': current,
        'total': total,
        'percentage': processing_state['progress']['percentage'],
        'filename': filename,
        'status': status
    })

    add_log(f"[{current}/{total}] {filename}: {status}")


def process_pdfs_background(api_key, extraction_method='gemini'):
    """Background thread for processing PDFs."""
    global processing_state

    try:
        with state_lock:
            processing_state['is_processing'] = True
            processing_state['results'] = {'processed': 0, 'failed': 0, 'flagged': 0}
            processing_state['logs'] = []

        add_log(f"Starting PDF processing with method: {extraction_method}")

        extractor = PDFExtractor(api_key=api_key, extraction_method=extraction_method)
        add_log(f"Using extraction method: {extractor.extraction_method}")

        summary = extractor.process_all_pdfs(callback=progress_callback)

        add_log(f"Processing complete: {summary['processed']} processed, {summary['failed']} failed")

        # Get final stats
        stats = extractor.get_status()
        with state_lock:
            processing_state['results']['flagged'] = stats['flagged_count']

        socketio.emit('complete', {
            'processed': summary['processed'],
            'failed': summary['failed'],
            'flagged': stats['flagged_count'],
            'output_file': summary['output_file']
        })

    except Exception as e:
        add_log(f"Error during processing: {str(e)}", level='error')
        socketio.emit('error', {'message': str(e)})

    finally:
        with state_lock:
            processing_state['is_processing'] = False


@app.route('/')
def index():
    """Main dashboard page."""
    # Get current stats
    unprocessed = get_unprocessed_pdfs()
    excel_handler = ExcelHandler()
    stats = excel_handler.get_statistics()

    # Count processed PDFs
    processed_pdfs = list(config.PROCESSED_FOLDER.glob("*.pdf"))
    failed_pdfs = list(config.FAILED_FOLDER.glob("*.pdf"))

    # Get current extraction method from config
    current_method = getattr(config, 'EXTRACTION_METHOD', 'gemini')

    return render_template('index.html',
        pending_count=len(unprocessed),
        processed_count=len(processed_pdfs),
        failed_count=len(failed_pdfs),
        extracted_rows=stats['extracted_count'],
        flagged_rows=stats['flagged_count'],
        is_processing=processing_state['is_processing'],
        has_api_key=bool(os.environ.get('GEMINI_API_KEY') or config.GEMINI_API_KEY != 'your-api-key-here'),
        mineru_available=MINERU_AVAILABLE,
        extraction_method=current_method
    )


@app.route('/upload', methods=['GET', 'POST'])
def upload():
    """Handle PDF file uploads."""
    if request.method == 'POST':
        if 'files' not in request.files:
            flash('No files selected', 'error')
            return redirect(request.url)

        files = request.files.getlist('files')
        uploaded_count = 0

        for file in files:
            if file and file.filename and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                filepath = config.INPUT_FOLDER / filename

                # Handle duplicate filenames
                counter = 1
                while filepath.exists():
                    stem = Path(filename).stem
                    suffix = Path(filename).suffix
                    filepath = config.INPUT_FOLDER / f"{stem}_{counter}{suffix}"
                    counter += 1

                file.save(str(filepath))
                uploaded_count += 1

        if uploaded_count > 0:
            flash(f'Successfully uploaded {uploaded_count} file(s)', 'success')
        else:
            flash('No valid PDF files uploaded', 'error')

        return redirect(url_for('index'))

    return render_template('upload.html')


@app.route('/process', methods=['POST'])
def start_processing():
    """Start the PDF processing."""
    if processing_state['is_processing']:
        return jsonify({'error': 'Processing already in progress'}), 400

    # Get API key from form or environment
    api_key = request.form.get('api_key') or os.environ.get('GEMINI_API_KEY') or config.GEMINI_API_KEY

    # Get extraction method from form or config
    extraction_method = request.form.get('extraction_method') or getattr(config, 'EXTRACTION_METHOD', 'gemini')

    # Validate extraction method
    if extraction_method not in ('gemini', 'mineru', 'hybrid'):
        extraction_method = 'gemini'

    # Check if API key is needed (not needed for mineru-only)
    if extraction_method != 'mineru':
        if not api_key or api_key == 'your-api-key-here':
            return jsonify({'error': 'No API key provided'}), 400

    # Check if MinerU is available when requested
    if extraction_method in ('mineru', 'hybrid') and not MINERU_AVAILABLE:
        if extraction_method == 'mineru':
            return jsonify({'error': 'MinerU is not installed. Install with: pip install "mineru[all]"'}), 400
        # For hybrid, fall back to gemini
        extraction_method = 'gemini'

    # Start processing in background thread
    thread = threading.Thread(target=process_pdfs_background, args=(api_key, extraction_method))
    thread.daemon = True
    thread.start()

    return jsonify({'status': 'started', 'method': extraction_method})


@app.route('/status')
def get_status():
    """Get current processing status."""
    excel_handler = ExcelHandler()
    stats = excel_handler.get_statistics()

    return jsonify({
        'is_processing': processing_state['is_processing'],
        'current_pdf': processing_state['current_pdf'],
        'progress': processing_state['progress'],
        'results': {
            'processed': processing_state['results']['processed'],
            'failed': processing_state['results']['failed'],
            'flagged': stats['flagged_count']
        },
        'pending_count': len(get_unprocessed_pdfs())
    })


@app.route('/logs')
def get_logs():
    """Get processing logs."""
    return jsonify({'logs': processing_state['logs']})


@app.route('/download')
def download_excel():
    """Download the output Excel file."""
    excel_path = config.OUTPUT_EXCEL_FILE

    if not excel_path.exists():
        flash('No output file available yet', 'error')
        return redirect(url_for('index'))

    return send_file(
        str(excel_path),
        as_attachment=True,
        download_name=f"extracted_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    )


@app.route('/preview/<sheet>')
def preview_sheet(sheet):
    """Preview a sheet from the Excel file."""
    excel_handler = ExcelHandler()

    sheet_map = {
        'extracted': ExcelHandler.SHEET_EXTRACTED,
        'flagged': ExcelHandler.SHEET_FLAGGED,
        'failed': ExcelHandler.SHEET_FAILED
    }

    if sheet not in sheet_map:
        return jsonify({'error': 'Invalid sheet name'}), 400

    df = excel_handler.export_to_dataframe(sheet_map[sheet])

    if df.empty:
        return jsonify({'headers': [], 'rows': [], 'count': 0})

    # Limit preview to 100 rows
    preview_df = df.head(100)

    return jsonify({
        'headers': list(preview_df.columns),
        'rows': preview_df.values.tolist(),
        'count': len(df),
        'showing': len(preview_df)
    })


@app.route('/files/<folder>')
def list_files(folder):
    """List files in a folder."""
    folder_map = {
        'input': config.INPUT_FOLDER,
        'processed': config.PROCESSED_FOLDER,
        'failed': config.FAILED_FOLDER
    }

    if folder not in folder_map:
        return jsonify({'error': 'Invalid folder'}), 400

    folder_path = folder_map[folder]
    files = []

    for pdf_file in sorted(folder_path.glob("*.pdf")):
        stat = pdf_file.stat()
        files.append({
            'name': pdf_file.name,
            'size': f"{stat.st_size / 1024:.1f} KB",
            'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M')
        })

    return jsonify({'files': files, 'count': len(files)})


@app.route('/settings', methods=['GET', 'POST'])
def settings():
    """Settings page for API key configuration."""
    if request.method == 'POST':
        api_key = request.form.get('api_key', '').strip()

        if api_key:
            # Store in environment for this session
            os.environ['GEMINI_API_KEY'] = api_key
            flash('API key saved for this session', 'success')
        else:
            flash('Please enter a valid API key', 'error')

        return redirect(url_for('settings'))

    current_key = os.environ.get('GEMINI_API_KEY', '')
    # Mask the key for display
    masked_key = f"{current_key[:8]}...{current_key[-4:]}" if len(current_key) > 12 else ''

    return render_template('settings.html', masked_key=masked_key)


@app.route('/clear/<folder>', methods=['POST'])
def clear_folder(folder):
    """Clear files from a folder."""
    import shutil

    folder_map = {
        'input': config.INPUT_FOLDER,
        'processed': config.PROCESSED_FOLDER,
        'failed': config.FAILED_FOLDER
    }

    if folder not in folder_map:
        return jsonify({'error': 'Invalid folder'}), 400

    folder_path = folder_map[folder]

    try:
        count = 0
        for pdf_file in folder_path.glob("*.pdf"):
            pdf_file.unlink()
            count += 1

        return jsonify({'status': 'success', 'deleted': count})

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/extract-single', methods=['POST'])
def extract_single():
    """Extract data from a single uploaded PDF (API endpoint)."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400

    file = request.files['file']
    api_key = request.form.get('api_key') or os.environ.get('GEMINI_API_KEY')

    if not api_key:
        return jsonify({'error': 'No API key provided'}), 400

    if not file or not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file'}), 400

    # Save temporarily
    filename = secure_filename(file.filename)
    temp_path = config.INPUT_FOLDER / f"_temp_{filename}"
    file.save(str(temp_path))

    try:
        extractor = PDFExtractor(api_key=api_key)
        result = extractor.process_single_pdf(temp_path)

        # Clean up temp file
        temp_path.unlink()

        return jsonify({
            'status': result['status'],
            'credit_note': result['credit_note'],
            'products_found': len(result.get('products', [])),
            'valid_rows': len(result.get('valid', [])),
            'flagged_rows': len(result.get('flagged', [])),
            'data': {
                'valid': result.get('valid', []),
                'flagged': result.get('flagged', [])
            }
        })

    except Exception as e:
        if temp_path.exists():
            temp_path.unlink()
        return jsonify({'error': str(e)}), 500


# SocketIO event handlers
@socketio.on('connect')
def handle_connect():
    """Handle client connection."""
    emit('status', {
        'is_processing': processing_state['is_processing'],
        'progress': processing_state['progress']
    })


@socketio.on('request_logs')
def handle_request_logs():
    """Send current logs to client."""
    emit('logs', {'logs': processing_state['logs']})


# Error handlers
@app.errorhandler(413)
def too_large(e):
    """Handle file too large error."""
    return jsonify({'error': 'File too large. Maximum size is 50MB.'}), 413


@app.errorhandler(500)
def server_error(e):
    """Handle server errors."""
    return jsonify({'error': 'Internal server error'}), 500


if __name__ == '__main__':
    print(f"""
    =====================================
    Pharmaceutical PDF Data Extractor
    =====================================

    Starting web server...

    Open http://localhost:5000 in your browser

    Folders:
      Input:     {config.INPUT_FOLDER}
      Processed: {config.PROCESSED_FOLDER}
      Failed:    {config.FAILED_FOLDER}
      Output:    {config.OUTPUT_FOLDER}

    Press Ctrl+C to stop
    """)

    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
