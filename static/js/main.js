/**
 * Main JavaScript for Pharma PDF Extractor
 */

// Global utilities
const Utils = {
    formatBytes: function(bytes) {
        if (bytes === 0) return '0 Bytes';
        const k = 1024;
        const sizes = ['Bytes', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
    },

    formatDate: function(dateStr) {
        const date = new Date(dateStr);
        return date.toLocaleDateString() + ' ' + date.toLocaleTimeString();
    },

    escapeHtml: function(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
};

// Status polling (fallback if WebSocket fails)
const StatusPoller = {
    interval: null,

    start: function(callback, intervalMs = 2000) {
        this.stop();
        this.interval = setInterval(function() {
            fetch('/status')
                .then(response => response.json())
                .then(callback)
                .catch(err => console.error('Status poll error:', err));
        }, intervalMs);
    },

    stop: function() {
        if (this.interval) {
            clearInterval(this.interval);
            this.interval = null;
        }
    }
};

// Toast notifications
const Toast = {
    show: function(message, type = 'info') {
        const toastContainer = document.getElementById('toastContainer') || this.createContainer();

        const toast = document.createElement('div');
        toast.className = `toast align-items-center text-white bg-${type} border-0`;
        toast.setAttribute('role', 'alert');
        toast.innerHTML = `
            <div class="d-flex">
                <div class="toast-body">${Utils.escapeHtml(message)}</div>
                <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
            </div>
        `;

        toastContainer.appendChild(toast);
        const bsToast = new bootstrap.Toast(toast, { autohide: true, delay: 5000 });
        bsToast.show();

        toast.addEventListener('hidden.bs.toast', function() {
            toast.remove();
        });
    },

    createContainer: function() {
        const container = document.createElement('div');
        container.id = 'toastContainer';
        container.className = 'toast-container position-fixed bottom-0 end-0 p-3';
        document.body.appendChild(container);
        return container;
    },

    success: function(message) { this.show(message, 'success'); },
    error: function(message) { this.show(message, 'danger'); },
    warning: function(message) { this.show(message, 'warning'); },
    info: function(message) { this.show(message, 'primary'); }
};

// File upload handler
const FileUploader = {
    selectedFiles: [],
    dropZone: null,
    fileInput: null,
    fileList: null,
    uploadBtn: null,

    init: function(config) {
        this.dropZone = document.getElementById(config.dropZoneId);
        this.fileInput = document.getElementById(config.fileInputId);
        this.fileList = document.getElementById(config.fileListId);
        this.uploadBtn = document.getElementById(config.uploadBtnId);

        if (!this.dropZone || !this.fileInput) return;

        this.bindEvents();
    },

    bindEvents: function() {
        const self = this;

        // Drag and drop
        this.dropZone.addEventListener('dragover', function(e) {
            e.preventDefault();
            self.dropZone.classList.add('dragover');
        });

        this.dropZone.addEventListener('dragleave', function(e) {
            e.preventDefault();
            self.dropZone.classList.remove('dragover');
        });

        this.dropZone.addEventListener('drop', function(e) {
            e.preventDefault();
            self.dropZone.classList.remove('dragover');
            self.handleFiles(e.dataTransfer.files);
        });

        // Click to browse
        this.dropZone.addEventListener('click', function() {
            self.fileInput.click();
        });

        // File input change
        this.fileInput.addEventListener('change', function() {
            self.handleFiles(this.files);
        });
    },

    handleFiles: function(files) {
        for (let file of files) {
            if (file.type === 'application/pdf' && !this.selectedFiles.find(f => f.name === file.name)) {
                this.selectedFiles.push(file);
            }
        }
        this.updateUI();
    },

    removeFile: function(index) {
        this.selectedFiles.splice(index, 1);
        this.updateUI();
    },

    updateUI: function() {
        // Update file list display
        if (this.fileList) {
            if (this.selectedFiles.length === 0) {
                this.fileList.innerHTML = '';
            } else {
                let html = '<div class="list-group">';
                this.selectedFiles.forEach((file, index) => {
                    html += `
                        <div class="list-group-item d-flex justify-content-between align-items-center">
                            <span><i class="bi bi-file-pdf text-danger"></i> ${Utils.escapeHtml(file.name)}</span>
                            <span>
                                <span class="badge bg-secondary me-2">${Utils.formatBytes(file.size)}</span>
                                <button type="button" class="btn btn-sm btn-outline-danger"
                                        onclick="FileUploader.removeFile(${index})">
                                    <i class="bi bi-x"></i>
                                </button>
                            </span>
                        </div>
                    `;
                });
                html += '</div>';
                this.fileList.innerHTML = html;
            }
        }

        // Update upload button
        if (this.uploadBtn) {
            this.uploadBtn.disabled = this.selectedFiles.length === 0;
        }

        // Update file input
        const dt = new DataTransfer();
        this.selectedFiles.forEach(f => dt.items.add(f));
        this.fileInput.files = dt.files;
    }
};

// Initialize on DOM ready
document.addEventListener('DOMContentLoaded', function() {
    // Check for WebSocket support and initialize Socket.IO if available
    if (typeof io !== 'undefined') {
        try {
            const socket = io();

            socket.on('connect', function() {
                console.log('WebSocket connected');
            });

            socket.on('disconnect', function() {
                console.log('WebSocket disconnected');
            });

            // Make socket globally available
            window.appSocket = socket;
        } catch (e) {
            console.warn('Could not initialize WebSocket:', e);
        }
    }

    // Initialize tooltips
    const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
    tooltipTriggerList.map(function(tooltipTriggerEl) {
        return new bootstrap.Tooltip(tooltipTriggerEl);
    });

    // Initialize popovers
    const popoverTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="popover"]'));
    popoverTriggerList.map(function(popoverTriggerEl) {
        return new bootstrap.Popover(popoverTriggerEl);
    });
});

// Export for global access
window.Utils = Utils;
window.StatusPoller = StatusPoller;
window.Toast = Toast;
window.FileUploader = FileUploader;
