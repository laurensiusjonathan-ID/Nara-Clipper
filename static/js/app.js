// Video Clipper Frontend JavaScript

let currentJobId = null;
let statusCheckInterval = null;
let allClips = [];
let selectedClipIds = new Set();
let currentClipId = null;
let currentSegments = [];
let originalSegmentTexts = new Map();
let reframeJobId = null;
let reframeCheckInterval = null;

// Smart Review UI State (Story 1.9) - deprecated, kept for compatibility
let isReviewGridExpanded = false;
const AUTO_SELECT_COUNT = 5;
let hoverPreviewTimer = null;

// Completion UI State
let completedJobId = null;

// Batch Processing State
let batchQueue = [];
let currentBatchId = null;
let batchStatusInterval = null;

// Default settings for per-video options
let defaultSettings = {
    language: 'id',
    speakers: 2
};

// Supported video formats and max file size
const SUPPORTED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm'];
const MAX_FILE_SIZE = 5 * 1024 * 1024 * 1024; // 5GB

// Initialize on page load
document.addEventListener('DOMContentLoaded', function() {
    setupFileUpload();
    setupDragAndDrop();
    loadDefaultSettings();
    clearServerBatchQueue(); // Clear any stale pending URLs from server
});

/**
 * Load default settings from server
 */
async function loadDefaultSettings() {
    try {
        const response = await fetch('/api/settings');
        const data = await response.json();
        const settings = data.settings || data;
        defaultSettings.language = settings.WHISPER_LANGUAGE || 'id';
        defaultSettings.speakers = settings.MAX_SPEAKERS || 2;

        // Apply defaults to UI dropdowns
        applyDefaultsToUI();
    } catch (error) {
        console.warn('Could not load default settings, using defaults');
    }
}

/**
 * Apply default settings to UI dropdowns
 */
function applyDefaultsToUI() {
    // Local File tab
    const fileLanguageSelect = document.getElementById('fileLanguageSelect');
    const fileSpeakersSelect = document.getElementById('fileSpeakersSelect');
    if (fileLanguageSelect) fileLanguageSelect.value = defaultSettings.language;
    if (fileSpeakersSelect) fileSpeakersSelect.value = defaultSettings.speakers;

    // Single URL tab
    const singleUrlLanguageSelect = document.getElementById('singleUrlLanguageSelect');
    const singleUrlSpeakersSelect = document.getElementById('singleUrlSpeakersSelect');
    if (singleUrlLanguageSelect) singleUrlLanguageSelect.value = defaultSettings.language;
    if (singleUrlSpeakersSelect) singleUrlSpeakersSelect.value = defaultSettings.speakers;
}

/**
 * Validate video file format and size (AC1, AC4)
 * @param {File} file - File to validate
 * @returns {string|null} - Error message or null if valid
 */
function validateVideoFile(file) {
    // Check format
    const ext = file.name.split('.').pop().toLowerCase();
    if (!SUPPORTED_FORMATS.includes(ext)) {
        return `Unsupported format: .${ext}. Supported formats: ${SUPPORTED_FORMATS.join(', ')}`;
    }

    // Check size
    if (file.size > MAX_FILE_SIZE) {
        const fileSizeGB = (file.size / (1024 * 1024 * 1024)).toFixed(2);
        const maxSizeGB = (MAX_FILE_SIZE / (1024 * 1024 * 1024)).toFixed(0);
        return `File size (${fileSizeGB}GB) exceeds maximum allowed (${maxSizeGB}GB)`;
    }

    return null;
}

/**
 * Validate URL format (AC3, AC4)
 * @param {string} url - URL to validate
 * @returns {string|null} - Error message or null if valid
 */
function validateUrl(url) {
    if (!url || !url.trim()) {
        return 'Please enter a URL';
    }

    url = url.trim();

    // Check URL scheme
    if (!url.startsWith('http://') && !url.startsWith('https://')) {
        return 'URL must start with http:// or https://';
    }

    // Basic URL pattern check
    try {
        new URL(url);
    } catch (e) {
        return 'Invalid URL format';
    }

    return null;
}

// Tab switching
function switchTab(tab) {
    const fileTab = document.getElementById('fileTab');
    const urlTab = document.getElementById('urlTab');
    const tabButtons = document.querySelectorAll('.tab-btn');

    if (tab === 'file') {
        fileTab.classList.add('active');
        urlTab.classList.remove('active');
        tabButtons[0].classList.remove('active');
        tabButtons[1].classList.add('active');
    } else {
        fileTab.classList.remove('active');
        urlTab.classList.add('active');
        tabButtons[0].classList.add('active');
        tabButtons[1].classList.remove('active');
    }
}

// URL Mode switching (Single vs Batch)
function switchUrlMode(mode) {
    const singleMode = document.getElementById('singleUrlMode');
    const batchMode = document.getElementById('batchUrlMode');
    const singleBtn = document.getElementById('singleModeBtn');
    const batchBtn = document.getElementById('batchModeBtn');

    if (mode === 'single') {
        singleMode.style.display = 'block';
        batchMode.style.display = 'none';
        singleBtn.classList.add('active');
        batchBtn.classList.remove('active');
    } else {
        singleMode.style.display = 'none';
        batchMode.style.display = 'block';
        singleBtn.classList.remove('active');
        batchBtn.classList.add('active');
    }
}

// Handle Enter key in single URL input
function handleSingleUrlKeypress(event) {
    if (event.key === 'Enter') {
        event.preventDefault();
        startSingleUrlProcessing();
    }
}

// Start single URL processing (uses original non-batch endpoint)
async function startSingleUrlProcessing() {
    const urlInput = document.getElementById('singleUrlInput');
    const url = urlInput.value.trim();

    const validationError = validateUrl(url);
    if (validationError) {
        showNotification(validationError, 'warning');
        return;
    }

    // Get per-video settings
    const language = document.getElementById('singleUrlLanguageSelect')?.value || defaultSettings.language;
    const speakers = parseInt(document.getElementById('singleUrlSpeakersSelect')?.value) || defaultSettings.speakers;

    const processBtn = document.getElementById('processSingleBtn');
    processBtn.disabled = true;
    processBtn.textContent = 'Starting...';

    try {
        showSection('progressSection');
        updateProgress(0, 'Starting download...');

        const response = await fetch('/api/download-video', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url: url,
                language: language,
                speakers: speakers
            })
        });

        const data = await response.json();

        if (data.error) {
            alert('Error: ' + data.error);
            resetUI();
            return;
        }

        currentJobId = data.job_id;
        startProgressMonitoring();

    } catch (error) {
        console.error('Single URL processing error:', error);
        alert('Processing failed: ' + error.message);
        resetUI();
    } finally {
        processBtn.disabled = false;
        processBtn.textContent = '🚀 Start Processing';
    }
}

// Global variable to store selected file
let selectedFile = null;

// Setup file upload
function setupFileUpload() {
    const fileInput = document.getElementById('fileInput');
    fileInput.addEventListener('change', function(e) {
        const file = e.target.files[0];
        if (file) {
            selectFile(file);
        }
    });
}

// Setup drag and drop
function setupDragAndDrop() {
    const uploadArea = document.getElementById('uploadArea');

    uploadArea.addEventListener('dragover', function(e) {
        e.preventDefault();
        uploadArea.style.background = '#f0f4ff';
    });

    uploadArea.addEventListener('dragleave', function(e) {
        e.preventDefault();
        uploadArea.style.background = '';
    });

    uploadArea.addEventListener('drop', function(e) {
        e.preventDefault();
        uploadArea.style.background = '';

        const files = e.dataTransfer.files;
        if (files.length > 0) {
            selectFile(files[0]);
        }
    });
}

// Select file (don't process yet)
function selectFile(file) {
    console.log('Selected file:', file.name);

    // Client-side validation
    const validationError = validateVideoFile(file);
    if (validationError) {
        alert('Validation error: ' + validationError);
        return;
    }

    // Store file for later processing
    selectedFile = file;

    // Update UI to show selected file
    document.getElementById('uploadPlaceholder').style.display = 'none';
    document.getElementById('uploadReady').style.display = 'block';
    document.getElementById('selectedFileName').textContent = file.name;
    document.getElementById('processButtonArea').style.display = 'block';
}

// Start processing (called when user clicks Process button)
async function startProcessing() {
    if (!selectedFile) {
        alert('Please select a file first');
        return;
    }

    // Disable button
    document.getElementById('processBtn').disabled = true;
    document.getElementById('processBtn').textContent = 'Uploading...';

    await uploadFile(selectedFile);
}

// Upload file
async function uploadFile(file) {
    console.log('Uploading file:', file.name);

    // Client-side validation (AC1, AC4)
    const validationError = validateVideoFile(file);
    if (validationError) {
        alert('Validation error: ' + validationError);
        return;
    }

    const formData = new FormData();
    formData.append('video', file);

    // Add source channel if provided
    const sourceChannel = document.getElementById('sourceChannelInput')?.value || '';
    if (sourceChannel) {
        formData.append('source_channel', sourceChannel);
    }

    // Add per-video settings
    const language = document.getElementById('fileLanguageSelect')?.value || defaultSettings.language;
    const speakers = document.getElementById('fileSpeakersSelect')?.value || defaultSettings.speakers;
    formData.append('language', language);
    formData.append('speakers', speakers);

    try {
        showSection('progressSection');
        updateProgress(0, 'Uploading video...');

        const response = await fetch('/api/upload', {
            method: 'POST',
            body: formData
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.error || 'Upload failed');
        }

        currentJobId = data.job_id;
        console.log('Job ID:', currentJobId);

        // Start monitoring progress
        startProgressMonitoring();

    } catch (error) {
        console.error('Upload error:', error);
        alert('Upload failed: ' + error.message);
        resetUI();
    }
}

// Download from URL
async function downloadFromUrl() {
    const urlInput = document.getElementById('urlInput');
    const url = urlInput.value.trim();

    // Client-side validation (AC3, AC4)
    const validationError = validateUrl(url);
    if (validationError) {
        alert('Validation error: ' + validationError);
        return;
    }

    console.log('Downloading from URL:', url);

    try {
        showSection('progressSection');
        updateProgress(0, 'Starting download...');

        const response = await fetch('/api/download-video', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ url: url })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.error || 'Download failed');
        }

        currentJobId = data.job_id;
        console.log('Job ID:', currentJobId);

        // Start monitoring progress
        startProgressMonitoring();

    } catch (error) {
        console.error('Download error:', error);
        alert('Download failed: ' + error.message);
        resetUI();
    }
}

// ============================================
// BATCH PROCESSING FUNCTIONS
// ============================================

/**
 * Handle Enter key press in URL input
 */
function handleUrlKeypress(event) {
    if (event.key === 'Enter') {
        event.preventDefault();
        addUrlToBatch();
    }
}

/**
 * Add URL to batch queue
 */
async function addUrlToBatch() {
    const urlInput = document.getElementById('urlInput');
    const url = urlInput.value.trim();

    // Validate URL
    const validationError = validateUrl(url);
    if (validationError) {
        showNotification(validationError, 'warning');
        return;
    }

    try {
        const response = await fetch('/api/batch/add', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: url })
        });

        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            return;
        }

        // Add to local queue (API returns {success, entry, pending_count})
        batchQueue.push(data.entry);

        // Clear input
        urlInput.value = '';

        // Update UI
        renderBatchQueue();

    } catch (error) {
        console.error('Error adding URL:', error);
        showNotification('Failed to add URL', 'error');
    }
}

/**
 * Remove URL from batch queue
 */
async function removeFromBatch(tempId) {
    try {
        const response = await fetch('/api/batch/remove', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ temp_id: tempId })
        });

        const data = await response.json();

        if (data.success) {
            // Remove from local queue
            batchQueue = batchQueue.filter(item => item.temp_id !== tempId);
            renderBatchQueue();
        }

    } catch (error) {
        console.error('Error removing URL:', error);
    }
}

/**
 * Clear all URLs from batch queue
 */
async function clearBatchQueue() {
    try {
        await fetch('/api/batch/clear', { method: 'POST' });
        batchQueue = [];
        renderBatchQueue();
    } catch (error) {
        console.error('Error clearing queue:', error);
    }
}

/**
 * Clear server batch queue on page load (silent, no UI update needed)
 */
async function clearServerBatchQueue() {
    try {
        await fetch('/api/batch/clear', { method: 'POST' });
        batchQueue = [];
    } catch (error) {
        console.error('Error clearing server queue:', error);
    }
}

/**
 * Render batch queue UI
 */
function renderBatchQueue() {
    const queueContainer = document.getElementById('batchQueue');
    const batchList = document.getElementById('batchList');
    const batchCount = document.getElementById('batchCount');

    if (batchQueue.length === 0) {
        queueContainer.style.display = 'none';
        return;
    }

    queueContainer.style.display = 'block';
    batchCount.textContent = `${batchQueue.length} video${batchQueue.length > 1 ? 's' : ''}`;

    batchList.innerHTML = batchQueue.map(item => {
        const displayUrl = truncateUrl(item.url, 40);
        const sourceIcon = getSourceIcon(item.url);
        const lang = item.language || defaultSettings.language;
        const spk = item.speakers || defaultSettings.speakers;

        return `
            <div class="batch-item" data-temp-id="${item.temp_id}">
                <span class="batch-item-icon">${sourceIcon}</span>
                <span class="batch-item-url" title="${item.url}">${displayUrl}</span>
                <div class="batch-item-settings">
                    <div class="batch-item-setting">
                        <span class="batch-item-setting-icon">🌐</span>
                        <select class="batch-item-select lang-select" onchange="updateBatchItemSetting('${item.temp_id}', 'language', this.value)">
                            <option value="id" ${lang === 'id' ? 'selected' : ''}>ID</option>
                            <option value="en" ${lang === 'en' ? 'selected' : ''}>EN</option>
                            <option value="auto" ${lang === 'auto' ? 'selected' : ''}>Auto</option>
                            <option value="ja" ${lang === 'ja' ? 'selected' : ''}>JA</option>
                            <option value="ko" ${lang === 'ko' ? 'selected' : ''}>KO</option>
                            <option value="zh" ${lang === 'zh' ? 'selected' : ''}>ZH</option>
                        </select>
                    </div>
                    <div class="batch-item-setting">
                        <span class="batch-item-setting-icon">👥</span>
                        <select class="batch-item-select speakers-select" onchange="updateBatchItemSetting('${item.temp_id}', 'speakers', parseInt(this.value))">
                            <option value="1" ${spk === 1 ? 'selected' : ''}>1</option>
                            <option value="2" ${spk === 2 ? 'selected' : ''}>2</option>
                            <option value="3" ${spk === 3 ? 'selected' : ''}>3</option>
                            <option value="4" ${spk === 4 ? 'selected' : ''}>4</option>
                            <option value="5" ${spk === 5 ? 'selected' : ''}>5</option>
                            <option value="6" ${spk === 6 ? 'selected' : ''}>6</option>
                        </select>
                    </div>
                </div>
                <button class="batch-item-remove" onclick="removeFromBatch('${item.temp_id}')">×</button>
            </div>
        `;
    }).join('');
}

/**
 * Update batch item setting
 */
function updateBatchItemSetting(tempId, key, value) {
    const item = batchQueue.find(i => i.temp_id === tempId);
    if (item) {
        item[key] = value;
    }
}

/**
 * Truncate URL for display
 */
function truncateUrl(url, maxLength) {
    if (url.length <= maxLength) return url;
    return url.substring(0, maxLength - 3) + '...';
}

/**
 * Get icon based on URL source
 */
function getSourceIcon(url) {
    if (url.includes('youtube.com') || url.includes('youtu.be')) return '🎬';
    if (url.includes('tiktok.com')) return '📱';
    if (url.includes('spotify.com')) return '🎧';
    if (url.includes('instagram.com')) return '📸';
    return '🔗';
}

/**
 * Start batch processing
 */
async function startBatchProcessing() {
    if (batchQueue.length === 0) {
        showNotification('No URLs in queue', 'warning');
        return;
    }

    try {
        // Disable generate button
        const generateBtn = document.getElementById('generateBatchBtn');
        generateBtn.disabled = true;
        generateBtn.textContent = 'Starting...';

        // Prepare items with their per-video settings
        const itemsWithSettings = batchQueue.map(item => ({
            temp_id: item.temp_id,
            language: item.language || defaultSettings.language,
            speakers: item.speakers || defaultSettings.speakers
        }));

        const response = await fetch('/api/batch/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: itemsWithSettings })
        });

        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            generateBtn.disabled = false;
            generateBtn.textContent = '🚀 Generate All';
            return;
        }

        currentBatchId = data.batch_id;

        // Clear local queue
        batchQueue = [];
        renderBatchQueue();

        // Hide upload section, show batch progress
        document.getElementById('uploadSection').style.display = 'none';
        document.getElementById('batchProgressSection').style.display = 'block';

        // Initialize batch progress UI
        initBatchProgressUI(data.job_ids);

        // Start polling batch status
        startBatchStatusPolling();

        generateBtn.disabled = false;
        generateBtn.textContent = '🚀 Generate All';

    } catch (error) {
        console.error('Error starting batch:', error);
        showNotification('Failed to start batch processing', 'error');

        const generateBtn = document.getElementById('generateBatchBtn');
        generateBtn.disabled = false;
        generateBtn.textContent = '🚀 Generate All';
    }
}

/**
 * Initialize batch progress UI with job list
 */
function initBatchProgressUI(jobIds) {
    const progressList = document.getElementById('batchProgressList');

    progressList.innerHTML = jobIds.map((jobId, index) => `
        <div class="batch-progress-item" data-job-id="${jobId}">
            <div class="batch-job-header">
                <span class="batch-job-number">#${index + 1}</span>
                <span class="batch-job-id">${jobId}</span>
                <span class="batch-job-status status-queued">QUEUED</span>
            </div>
            <div class="batch-job-info">
                <span class="batch-job-message">Waiting in queue...</span>
            </div>
            <div class="batch-job-progress">
                <div class="batch-progress-bar">
                    <div class="batch-progress-fill" style="width: 0%"></div>
                </div>
                <span class="batch-progress-percent">0%</span>
            </div>
        </div>
    `).join('');
}

/**
 * Start polling batch status
 */
function startBatchStatusPolling() {
    if (batchStatusInterval) {
        clearInterval(batchStatusInterval);
    }

    checkBatchStatus();
    batchStatusInterval = setInterval(checkBatchStatus, 2000);
}

/**
 * Check batch status
 */
async function checkBatchStatus() {
    try {
        const response = await fetch('/api/batch/status');
        const data = await response.json();

        if (data.status === 'no_batch') {
            stopBatchStatusPolling();
            return;
        }

        // Update job statuses
        if (data.job_statuses) {
            data.job_statuses.forEach(updateJobProgressUI);
        }

        // Check if batch is complete
        if (data.status === 'COMPLETED') {
            stopBatchStatusPolling();
            showBatchComplete(data);
        }

    } catch (error) {
        console.error('Error checking batch status:', error);
    }
}

/**
 * Update individual job progress UI
 */
function updateJobProgressUI(jobStatus) {
    const jobElement = document.querySelector(`.batch-progress-item[data-job-id="${jobStatus.job_id}"]`);
    if (!jobElement) return;

    const statusEl = jobElement.querySelector('.batch-job-status');
    const messageEl = jobElement.querySelector('.batch-job-message');
    const progressFill = jobElement.querySelector('.batch-progress-fill');
    const progressPercent = jobElement.querySelector('.batch-progress-percent');

    // Update status badge
    const stateClass = `status-${jobStatus.state.toLowerCase()}`;
    statusEl.className = `batch-job-status ${stateClass}`;
    statusEl.textContent = jobStatus.state;

    // Update message
    messageEl.textContent = jobStatus.message || getDefaultMessage(jobStatus.state);

    // Update progress
    const progress = jobStatus.overall_progress || 0;
    progressFill.style.width = `${progress}%`;
    progressPercent.textContent = `${progress}%`;

    // Show source URL if available
    if (jobStatus.source_url) {
        const infoEl = jobElement.querySelector('.batch-job-info');
        if (!infoEl.querySelector('.batch-job-url')) {
            const urlSpan = document.createElement('span');
            urlSpan.className = 'batch-job-url';
            urlSpan.textContent = truncateUrl(jobStatus.source_url, 40);
            urlSpan.title = jobStatus.source_url;
            infoEl.insertBefore(urlSpan, infoEl.firstChild);
        }
    }

    // Add "Open Folder" button when completed
    if (jobStatus.state === 'COMPLETED' && !jobElement.querySelector('.batch-job-open-folder')) {
        const actionsDiv = document.createElement('div');
        actionsDiv.className = 'batch-job-actions';
        actionsDiv.innerHTML = `
            <button onclick="openFinalFolder('${jobStatus.job_id}')" class="btn btn-sm btn-primary batch-job-open-folder">
                📂 Open Folder
            </button>
        `;
        jobElement.appendChild(actionsDiv);
    }
}

/**
 * Get default message for state
 */
function getDefaultMessage(state) {
    const messages = {
        'QUEUED': 'Waiting in queue...',
        'DOWNLOADING': 'Downloading video...',
        'TRANSCRIBING': 'Transcribing audio...',
        'ANALYZING': 'Analyzing content...',
        'COMPOSING': 'Generating clips...',
        'COMPLETED': 'Complete!',
        'FAILED': 'Processing failed'
    };
    return messages[state] || state;
}

/**
 * Stop polling batch status
 */
function stopBatchStatusPolling() {
    if (batchStatusInterval) {
        clearInterval(batchStatusInterval);
        batchStatusInterval = null;
    }
}

/**
 * Show batch completion message
 */
function showBatchComplete(batchData) {
    const summary = batchData.summary || {};
    const completed = summary.completed || 0;
    const failed = summary.failed || 0;
    const total = summary.total || 0;

    showNotification(
        `Batch complete! ${completed}/${total} successful${failed > 0 ? `, ${failed} failed` : ''}`,
        failed === 0 ? 'success' : 'warning'
    );

    // Add "Process More" button
    const progressSection = document.getElementById('batchProgressSection');
    const card = progressSection.querySelector('.card');

    if (!card.querySelector('.batch-complete-actions')) {
        const actionsDiv = document.createElement('div');
        actionsDiv.className = 'batch-complete-actions';
        actionsDiv.innerHTML = `
            <button onclick="returnToUpload()" class="btn btn-primary">
                📤 Process More Videos
            </button>
        `;
        card.appendChild(actionsDiv);
    }
}

/**
 * Return to upload section
 */
function returnToUpload() {
    document.getElementById('batchProgressSection').style.display = 'none';
    document.getElementById('uploadSection').style.display = 'block';

    // Reset batch state
    currentBatchId = null;
    batchQueue = [];
    renderBatchQueue();
}

// Start progress monitoring
function startProgressMonitoring() {
    // Clear any existing interval
    if (statusCheckInterval) {
        clearInterval(statusCheckInterval);
    }

    // Check status every 2 seconds (AC6)
    statusCheckInterval = setInterval(checkStatus, 2000);
    checkStatus(); // Check immediately
}

// Check job status
async function checkStatus() {
    if (!currentJobId) return;

    try {
        const response = await fetch(`/api/status/${currentJobId}`);
        const data = await response.json();

        console.log('Status:', data);

        // Update UI with progress and ETA
        updateProgress(data.overall_progress || data.progress || 0, data.message, data.eta);

        // Handle different states
        if (data.state === 'COMPLETED') {
            clearInterval(statusCheckInterval);
            loadClips();
        } else if (data.state === 'FAILED') {
            clearInterval(statusCheckInterval);
            showError(data.error, data.recovery_suggestion);
            resetUI();
        }
        // For other states (QUEUED, TRANSCRIBING, ANALYZING, CLIPPING, COMPOSING), keep polling

    } catch (error) {
        console.error('Status check error:', error);
    }
}

// Update progress bar with ETA display
function updateProgress(percent, message, eta) {
    const progressFill = document.getElementById('progressFill');
    const progressPercent = document.getElementById('progressPercent');
    const statusText = document.getElementById('statusText');

    progressFill.style.width = percent + '%';
    progressPercent.textContent = percent + '%';
    
    // Format message with ETA if available
    let displayMessage = message;
    if (eta && eta > 0) {
        const minutes = Math.floor(eta / 60);
        const seconds = eta % 60;
        if (minutes > 0) {
            displayMessage += ` (${minutes} menit ${seconds} detik tersisa)`;
        } else {
            displayMessage += ` (${seconds} detik tersisa)`;
        }
    }
    
    statusText.textContent = displayMessage;
}

// Show error with recovery suggestion
function showError(errorMsg, recoverySuggestion) {
    let message = 'Error: ' + errorMsg;
    if (recoverySuggestion) {
        message += '\n\n' + recoverySuggestion;
    }
    alert(message);
}

// Load generated clips
async function loadClips() {
    if (!currentJobId) return;

    try {
        const response = await fetch(`/api/clips/${currentJobId}`);
        const data = await response.json();

        console.log('Clips:', data);

        if (data.clips) {
            allClips = data.clips;
            completedJobId = currentJobId;

            // Show completion UI with clip count
            showCompletionUI(allClips.length);
        } else {
            displayClips(data);
        }

    } catch (error) {
        console.error('Load clips error:', error);
        alert('Failed to load clips: ' + error.message);
    }
}

/**
 * Show completion UI after processing
 */
function showCompletionUI(clipCount) {
    document.getElementById('totalClipsGenerated').textContent = clipCount;

    // Hide progress section and show completion
    document.getElementById('progressSection').style.display = 'none';
    document.getElementById('completionSection').style.display = 'block';
    document.getElementById('completionSection').scrollIntoView({ behavior: 'smooth' });
}

/**
 * Open final folder in file explorer
 */
async function openFinalFolder(jobId = null) {
    const targetJobId = jobId || completedJobId || currentJobId;
    if (!targetJobId) {
        alert('No job to open folder for');
        return;
    }

    try {
        const response = await fetch(`/api/open-folder/${targetJobId}`, {
            method: 'POST'
        });
        const data = await response.json();

        if (!data.success) {
            alert('Failed to open folder: ' + (data.error || 'Unknown error'));
        }
    } catch (error) {
        console.error('Open folder error:', error);
        alert('Failed to open folder: ' + error.message);
    }
}

/**
 * Process another video - reset UI
 */
function processAnotherVideo() {
    // Reset state
    currentJobId = null;
    completedJobId = null;
    allClips = [];
    selectedClipIds.clear();

    // Hide completion section
    document.getElementById('completionSection').style.display = 'none';

    // Show upload section
    document.getElementById('uploadSection').style.display = 'block';
    document.getElementById('uploadSection').scrollIntoView({ behavior: 'smooth' });

    // Reset file input
    document.getElementById('fileInput').value = '';
    document.getElementById('uploadPlaceholder').style.display = 'block';
    document.getElementById('uploadReady').style.display = 'none';
    document.getElementById('processButtonArea').style.display = 'none';
}

// ============================================
// SMART REVIEW UI FUNCTIONS (Story 1.9)
// ============================================

/**
 * Show the Smart Review UI with auto-selected top clips
 */
function showSmartReviewUI(clips) {
    // Update total count
    document.getElementById('totalClipsGenerated').textContent = clips.length;
    document.getElementById('exportAllCount').textContent = clips.length;

    // Auto-select top 5 (or all if less than 5)
    const autoSelectCount = Math.min(AUTO_SELECT_COUNT, clips.length);
    selectedClipIds.clear();

    for (let i = 0; i < autoSelectCount; i++) {
        const clipId = clips[i].clip_id || clips[i].id;
        selectedClipIds.add(clipId);
    }

    // Update primary CTA button text
    const exportTopBtn = document.getElementById('exportTopBtn');
    exportTopBtn.textContent = `⭐ Export Top ${autoSelectCount}`;

    // Display the smart grid (hidden by default)
    displaySmartClipsGrid(clips);

    // Update selection counts
    updateSmartSelectionUI();

    // Hide progress section and show smart review
    document.getElementById('progressSection').style.display = 'none';
    document.getElementById('smartReviewSection').style.display = 'block';
    document.getElementById('smartReviewSection').scrollIntoView({ behavior: 'smooth' });
}

/**
 * Display clips grid with score badges and preview support
 */
function displaySmartClipsGrid(clips) {
    const grid = document.getElementById('smartClipsGrid');

    grid.innerHTML = clips.map((clip, index) => {
        const clipId = clip.clip_id || clip.id;
        const score = clip.quality_score ? Math.round(clip.quality_score * 10) :
                      clip.viral_score ? Math.round(clip.viral_score) : 'N/A';
        const duration = clip.duration ? formatDuration(clip.duration) :
                        formatDuration(clip.end - clip.start);
        const isTopClip = index < AUTO_SELECT_COUNT;
        const isSelected = selectedClipIds.has(clipId);
        const videoUrl = clip.video_url || `/api/clips/${currentJobId}/${clipId}/video`;

        return `
        <div class="clip-card ${isTopClip ? 'top-5' : ''} ${isSelected ? 'selected' : ''}"
             data-clip-id="${clipId}"
             data-video-url="${videoUrl}"
             data-score="${score}"
             onclick="toggleSmartClipSelection(${clipId})"
             onmouseenter="startHoverPreview(this)"
             onmouseleave="stopHoverPreview()">

            ${isTopClip ? `<span class="rank-indicator">#${index + 1}</span>` : ''}
            <span class="score-badge">${score}</span>

            <div class="clip-preview-container">
                <video class="clip-thumbnail" muted loop preload="metadata">
                    <source src="${videoUrl}" type="video/mp4">
                </video>
                <div class="play-overlay">▶</div>
            </div>

            <div class="clip-card-header">
                <h3 class="clip-title">${clip.title || `Clip #${clipId}`}</h3>
            </div>

            <div class="clip-info">
                <span class="clip-duration">⏱️ ${duration}</span>
                <span class="clip-time">🕐 ${formatDuration(clip.start)} - ${formatDuration(clip.end)}</span>
            </div>

            <div class="clip-actions">
                <button class="btn btn-secondary" onclick="event.stopPropagation(); openClipEdit(${clipId})">
                    📝 Edit Caption
                </button>
            </div>
        </div>
        `;
    }).join('');
}

/**
 * Toggle clip selection in smart grid
 */
function toggleSmartClipSelection(clipId) {
    const card = document.querySelector(`.smart-grid .clip-card[data-clip-id="${clipId}"]`);

    if (selectedClipIds.has(clipId)) {
        selectedClipIds.delete(clipId);
        card.classList.remove('selected');
    } else {
        selectedClipIds.add(clipId);
        card.classList.add('selected');
    }

    updateSmartSelectionUI();
}

/**
 * Update selection count displays
 */
function updateSmartSelectionUI() {
    const count = selectedClipIds.size;
    const total = allClips.length;

    document.getElementById('selectedCountDisplay').textContent =
        `${count} of ${total} clips selected`;
    document.getElementById('exportSelectedCount').textContent = count;

    // Update primary CTA if selection differs from top 5
    const topCount = Math.min(AUTO_SELECT_COUNT, total);
    const exportTopBtn = document.getElementById('exportTopBtn');

    if (count !== topCount || !areTopClipsSelected()) {
        exportTopBtn.textContent = `⭐ Export Selected (${count})`;
    } else {
        exportTopBtn.textContent = `⭐ Export Top ${topCount}`;
    }
}

/**
 * Check if top N clips are selected
 */
function areTopClipsSelected() {
    const topCount = Math.min(AUTO_SELECT_COUNT, allClips.length);

    for (let i = 0; i < topCount; i++) {
        const clipId = allClips[i].clip_id || allClips[i].id;
        if (!selectedClipIds.has(clipId)) {
            return false;
        }
    }

    return selectedClipIds.size === topCount;
}

/**
 * Toggle review grid visibility
 */
function toggleReviewGrid() {
    const container = document.getElementById('reviewGridContainer');
    const btn = document.getElementById('customizeBtn');

    isReviewGridExpanded = !isReviewGridExpanded;

    if (isReviewGridExpanded) {
        container.style.display = 'block';
        btn.textContent = '▲ Hide Selection';
    } else {
        container.style.display = 'none';
        btn.textContent = '▼ Customize Selection';
    }
}

/**
 * Export top clips (primary CTA)
 */
async function exportTopClips() {
    if (selectedClipIds.size === 0) {
        showNotification('No clips selected', 'warning');
        return;
    }

    await startExport(Array.from(selectedClipIds));
}

/**
 * Export all clips
 */
async function exportAllClips() {
    const allClipIds = allClips.map(c => c.clip_id || c.id);
    await startExport(allClipIds);
}

/**
 * Export selected clips
 */
async function exportSelectedClips() {
    if (selectedClipIds.size === 0) {
        showNotification('No clips selected', 'warning');
        return;
    }

    await startExport(Array.from(selectedClipIds));
}

/**
 * Start export process
 */
async function startExport(clipIds) {
    try {
        // Show export overlay
        showExportOverlay();
        updateExportProgress(0, 'Preparing export...');

        // Call export API (Story 1.10)
        const response = await fetch(`/api/jobs/${currentJobId}/export`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                clip_ids: clipIds,
                open_folder: true
            })
        });

        const data = await response.json();

        if (data.error) {
            hideExportOverlay();
            showNotification(data.error, 'error');
            return;
        }

        // Export completed (synchronous export)
        if (data.status === 'completed') {
            updateExportProgress(100, `Export complete! ${data.exported_count} clips exported.`);

            // Show completion notification with actions
            setTimeout(() => {
                hideExportOverlay();
                showExportCompleteModal(data);
            }, 1000);
        } else {
            // If async, poll for status
            pollExportStatus(data.export_id);
        }

    } catch (error) {
        console.error('Error starting export:', error);
        hideExportOverlay();
        showNotification('Failed to start export process', 'error');
    }
}

/**
 * Show export progress overlay
 */
function showExportOverlay() {
    let overlay = document.getElementById('exportOverlay');
    if (!overlay) {
        overlay = document.createElement('div');
        overlay.id = 'exportOverlay';
        overlay.className = 'export-overlay';
        overlay.innerHTML = `
            <h3 id="exportTitle">Exporting Clips...</h3>
            <div class="export-progress-bar">
                <div class="export-progress-fill" id="exportProgressFill" style="width: 0%"></div>
            </div>
            <p class="export-status" id="exportStatus">Preparing...</p>
        `;
        document.body.appendChild(overlay);
    }
    overlay.style.display = 'flex';
}

/**
 * Hide export overlay
 */
function hideExportOverlay() {
    const overlay = document.getElementById('exportOverlay');
    if (overlay) {
        overlay.style.display = 'none';
    }
}

/**
 * Update export progress display
 */
function updateExportProgress(percent, statusText) {
    const fill = document.getElementById('exportProgressFill');
    const status = document.getElementById('exportStatus');

    if (fill) fill.style.width = `${percent}%`;
    if (status) status.textContent = statusText;
}

/**
 * Poll export status for async exports
 */
async function pollExportStatus(exportId) {
    try {
        const response = await fetch(`/api/exports/${currentJobId}/${exportId}/status`);
        const data = await response.json();

        if (data.status === 'completed') {
            updateExportProgress(100, `Export complete! ${data.exported_count} clips exported.`);
            setTimeout(() => {
                hideExportOverlay();
                showExportCompleteModal(data);
            }, 1000);
        } else if (data.status === 'in_progress') {
            updateExportProgress(
                data.progress_percent,
                `Exporting clip ${data.current_clip} of ${data.total_clips}...`
            );
            setTimeout(() => pollExportStatus(exportId), 500);
        } else if (data.status === 'failed') {
            hideExportOverlay();
            showNotification('Export failed: ' + (data.errors?.join(', ') || 'Unknown error'), 'error');
        }
    } catch (error) {
        hideExportOverlay();
        showNotification('Failed to check export status', 'error');
    }
}

/**
 * Show export complete modal with actions
 */
function showExportCompleteModal(data) {
    const exportedCount = data.exported_count || 0;
    const outputFolder = data.output_folder || '';
    const files = data.files || [];

    // Create file list HTML
    let fileListHtml = '';
    if (files.length > 0) {
        fileListHtml = '<ul class="exported-files-list">';
        files.forEach(file => {
            fileListHtml += `<li>${file.name} (${file.size_mb} MB)</li>`;
        });
        fileListHtml += '</ul>';
    }

    // Show modal
    const modalHtml = `
        <div class="modal-overlay" id="exportCompleteModal">
            <div class="modal-content">
                <h2>Export Complete!</h2>
                <p>${exportedCount} clips exported successfully.</p>
                ${fileListHtml}
                <p class="folder-path">Location: ${outputFolder}</p>
                <div class="modal-actions">
                    <button onclick="processAnotherVideo()" class="btn btn-secondary">
                        Process Another Video
                    </button>
                    <button onclick="closeExportCompleteModal()" class="btn btn-primary">
                        Done
                    </button>
                </div>
            </div>
        </div>
    `;

    document.body.insertAdjacentHTML('beforeend', modalHtml);
}

/**
 * Close export complete modal
 */
function closeExportCompleteModal() {
    const modal = document.getElementById('exportCompleteModal');
    if (modal) {
        modal.remove();
    }
}

/**
 * Reset UI and allow processing another video
 */
function processAnotherVideo() {
    closeExportCompleteModal();

    // Reset state
    currentJobId = null;
    clips = [];
    selectedClipIds = new Set();
    isReviewGridExpanded = false;

    // Hide all sections except upload
    document.getElementById('smartReviewSection').style.display = 'none';
    document.getElementById('reframeProgressSection').style.display = 'none';
    document.getElementById('progressSection').style.display = 'none';
    document.getElementById('resultsSection').style.display = 'none';

    // Show upload section
    document.getElementById('uploadSection').style.display = 'block';

    showNotification('Ready for another video!', 'info');
}

/**
 * Start hover preview
 */
function startHoverPreview(cardElement) {
    const delay = 300; // ms

    hoverPreviewTimer = setTimeout(() => {
        const video = cardElement.querySelector('.clip-thumbnail');
        if (video) {
            video.play().catch(e => console.log('Preview play prevented:', e));
        }
    }, delay);
}

/**
 * Stop hover preview
 */
function stopHoverPreview() {
    if (hoverPreviewTimer) {
        clearTimeout(hoverPreviewTimer);
        hoverPreviewTimer = null;
    }

    // Stop all video previews
    document.querySelectorAll('.clip-thumbnail').forEach(video => {
        video.pause();
        video.currentTime = 0;
    });
}

// Display clips as grid of cards (new editor UI)
function displayClipsGrid(clips) {
    const grid = document.getElementById('clipsGrid');
    grid.innerHTML = clips.map(clip => {
        const clipId = clip.clip_id || clip.id;
        const score = clip.quality_score ? (clip.quality_score * 10).toFixed(1) : 'N/A';
        const duration = clip.duration ? formatDuration(clip.duration) : formatDuration(clip.end - clip.start);

        return `
        <div class="clip-card" data-clip-id="${clipId}" onclick="toggleClipSelection(${clipId})">
            <div class="clip-card-header">
                <h3 class="clip-title">${clip.title || `Clip #${clipId}`}</h3>
                <span class="clip-score">${score}</span>
            </div>

            <div class="clip-info">
                <span class="clip-duration">⏱️ ${duration}</span>
                <span class="clip-time">🕐 ${formatDuration(clip.start)} - ${formatDuration(clip.end)}</span>
            </div>

            <span class="clip-status ${clip.edited ? 'edited' : 'not-edited'}">
                ${clip.edited ? '✏️ Edited' : '📝 Not Edited'}
            </span>

            <div class="clip-actions">
                <button class="btn btn-secondary" onclick="event.stopPropagation(); openClipEdit(${clipId})">
                    📝 Edit Caption
                </button>
            </div>
        </div>
        `;
    }).join('');
}

// Toggle clip selection
function toggleClipSelection(clipId) {
    const card = document.querySelector(`.clip-card[data-clip-id="${clipId}"]`);

    if (selectedClipIds.has(clipId)) {
        selectedClipIds.delete(clipId);
        card.classList.remove('selected');
    } else {
        selectedClipIds.add(clipId);
        card.classList.add('selected');
    }

    updateSelectionUI();
}

// Update selection count and button state
function updateSelectionUI() {
    const count = selectedClipIds.size;
    document.getElementById('selectedCount').textContent = `${count} clip${count !== 1 ? 's' : ''} selected`;
    document.getElementById('proceedToReframeBtn').disabled = count === 0;
}

// Show reframe config section
function showReframeConfig() {
    // Hide clips section
    document.getElementById('clipsSelectionSection').style.display = 'none';

    // Show reframe config section
    document.getElementById('reframeConfigSection').style.display = 'block';

    // Display selected clips
    displaySelectedClips();
}

// Display selected clips in config
function displaySelectedClips() {
    const container = document.getElementById('selectedClipsList');
    const countEl = document.getElementById('configSelectedCount');

    container.innerHTML = '';

    selectedClipIds.forEach(clipId => {
        const clip = allClips.find(c => (c.clip_id || c.id) === clipId);
        if (!clip) return;

        const chip = document.createElement('div');
        chip.className = 'selected-clip-chip';
        chip.innerHTML = `
            <span>Clip #${clipId}: ${clip.title || clip.reason || 'Untitled'}</span>
            <button class="remove-btn" onclick="removeFromSelection(${clipId})">×</button>
        `;
        container.appendChild(chip);
    });

    countEl.textContent = selectedClipIds.size;

    // Update summary
    updateReframeSummary();
}

// Remove clip from selection
function removeFromSelection(clipId) {
    selectedClipIds.delete(clipId);
    displaySelectedClips();

    // Also uncheck in grid
    const card = document.querySelector(`.clip-card[data-clip-id="${clipId}"]`);
    if (card) {
        card.classList.remove('selected');
    }
}

// Update reframe summary
function updateReframeSummary() {
    const clipCount = selectedClipIds.size;
    const resCount = getSelectedResolutions().length;
    const total = clipCount * resCount;

    document.getElementById('summaryClipCount').textContent = clipCount;
    document.getElementById('summaryResCount').textContent = resCount;
    document.getElementById('totalOutputCount').textContent = total;
}

// Get selected resolutions
function getSelectedResolutions() {
    const resolutions = [];

    if (document.getElementById('res9x16')?.checked) resolutions.push('9:16');
    if (document.getElementById('res4x5')?.checked) resolutions.push('4:5');
    if (document.getElementById('res1x1')?.checked) resolutions.push('1:1');

    // Default to 9:16 if none selected
    if (resolutions.length === 0) {
        resolutions.push('9:16');
    }

    return resolutions;
}

// Get selected reframe mode
function getReframeMode() {
    const selected = document.querySelector('input[name="reframeMode"]:checked');
    return selected ? selected.value : 'scale_to_fit';
}

// Back to clips from config
function backToClipsFromConfig() {
    document.getElementById('reframeConfigSection').style.display = 'none';
    document.getElementById('clipsSelectionSection').style.display = 'block';
}

// Start reframe process
async function startReframeProcess() {
    if (selectedClipIds.size === 0) {
        showNotification('Please select at least one clip', 'warning');
        return;
    }

    const resolutions = getSelectedResolutions();
    const reframeMode = getReframeMode();
    const captionEnabled = document.getElementById('captionEnabled')?.checked ?? true;

    try {
        const response = await fetch(`/api/reframe/${currentJobId}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                selected_clips: Array.from(selectedClipIds),
                resolutions: resolutions,
                reframe_mode: reframeMode,
                caption_enabled: captionEnabled
            })
        });

        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            return;
        }

        reframeJobId = data.job_id;

        // Show progress section
        document.getElementById('reframeConfigSection').style.display = 'none';
        document.getElementById('reframeProgressSection').style.display = 'block';

        // Start checking progress
        startReframeProgressCheck();

    } catch (error) {
        console.error('Error starting reframe:', error);
        showNotification('Failed to start reframe process', 'error');
    }
}

// Start checking reframe progress
function startReframeProgressCheck() {
    if (reframeCheckInterval) {
        clearInterval(reframeCheckInterval);
    }

    checkReframeProgress();
    reframeCheckInterval = setInterval(checkReframeProgress, 2000);
}

// Check reframe progress
async function checkReframeProgress() {
    try {
        const response = await fetch(`/api/reframe/${reframeJobId}/status`);
        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            stopReframeProgressCheck();
            return;
        }

        // Update UI
        document.getElementById('reframeStatusText').textContent =
            data.status === 'completed' ? 'Processing complete!' : 'Generating videos...';
        document.getElementById('reframeProgressFill').style.width = `${data.progress}%`;
        document.getElementById('reframeProgressPercent').textContent = `${data.progress}%`;
        document.getElementById('completedCount').textContent = data.completed_clips;
        document.getElementById('totalCount').textContent = data.total_clips;

        // Check if complete
        if (data.status === 'completed') {
            stopReframeProgressCheck();
            showReframeResults(data.results);
        }

    } catch (error) {
        console.error('Error checking progress:', error);
    }
}

// Stop checking reframe progress
function stopReframeProgressCheck() {
    if (reframeCheckInterval) {
        clearInterval(reframeCheckInterval);
        reframeCheckInterval = null;
    }
}

// Show reframe results
function showReframeResults(results) {
    showNotification(
        `Successfully generated ${results.length} videos!`,
        'success'
    );

    // Show download button
    document.getElementById('downloadBtn').style.display = 'inline-block';
}

// Download reframed clips
async function downloadReframedClips() {
    try {
        const response = await fetch(`/api/download/${currentJobId}`);

        if (response.ok) {
            // Trigger download
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `clips_${currentJobId}.zip`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            window.URL.revokeObjectURL(url);
        }

    } catch (error) {
        console.error('Error downloading:', error);
        showNotification('Failed to download clips', 'error');
    }
}

// Open clip edit mode
async function openClipEdit(clipId) {
    currentClipId = clipId;

    try {
        // Fetch clip data
        const response = await fetch(`/api/clips/${currentJobId}/${clipId}`);
        const data = await response.json();

        if (data.error) {
            showNotification(data.error, 'error');
            return;
        }

        // Set video source
        const video = document.getElementById('editorVideo');
        video.src = data.video_url;

        // Store segments
        currentSegments = data.caption.segments;
        originalSegmentTexts.clear();

        // Display segments
        displaySegments(currentSegments);

        // Set title
        const clip = allClips.find(c => (c.clip_id || c.id) === clipId);
        document.getElementById('editorClipTitle').textContent =
            clip?.title || `Edit Caption - Clip #${clipId}`;

        // Show editor section
        document.getElementById('clipsSelectionSection').style.display = 'none';
        document.getElementById('clipEditSection').style.display = 'block';

        // Setup video listeners
        setupVideoListeners();

    } catch (error) {
        console.error('Error loading clip:', error);
        showNotification('Failed to load clip', 'error');
    }
}

// Display segments
function displaySegments(segments) {
    const container = document.getElementById('segmentsList');
    container.innerHTML = '';

    segments.forEach((seg, index) => {
        // Store original text
        originalSegmentTexts.set(index, seg.text);

        const segmentEl = document.createElement('div');
        segmentEl.className = 'segment-item';
        segmentEl.dataset.index = index;
        segmentEl.dataset.start = seg.start;
        segmentEl.dataset.end = seg.end;

        segmentEl.innerHTML = `
            <div class="segment-time">
                [${formatDuration(seg.start)} - ${formatDuration(seg.end)}]
            </div>
            <textarea
                class="segment-text"
                data-index="${index}"
                placeholder="Enter caption text..."
            >${seg.text}</textarea>
        `;

        // Add click listener to jump video to timestamp
        segmentEl.addEventListener('click', (e) => {
            if (e.target.classList.contains('segment-text')) {
                return; // Don't jump if clicking textarea
            }
            jumpToSegment(seg.start, seg.end);
        });

        // Add change listener to track changes
        const textarea = segmentEl.querySelector('.segment-text');
        textarea.addEventListener('input', () => {
            if (textarea.value !== originalSegmentTexts.get(index)) {
                textarea.classList.add('changed');
            } else {
                textarea.classList.remove('changed');
            }
        });

        container.appendChild(segmentEl);
    });

    // Update segment count
    document.getElementById('segmentCount').textContent =
        `${segments.length} segment${segments.length !== 1 ? 's' : ''}`;
}

// Setup video event listeners
function setupVideoListeners() {
    const video = document.getElementById('editorVideo');
    const loopToggle = document.getElementById('loopToggle');
    const speedSelect = document.getElementById('speedSelect');
    const syncToggle = document.getElementById('syncToggle');

    // Loop toggle
    loopToggle.addEventListener('change', () => {
        video.loop = loopToggle.checked;
    });

    // Speed select
    speedSelect.addEventListener('change', () => {
        video.playbackRate = parseFloat(speedSelect.value);
    });

    // Update time display
    video.addEventListener('timeupdate', () => {
        document.getElementById('currentTime').textContent =
            formatDuration(video.currentTime);

        // Auto-highlight active segment
        if (syncToggle.checked) {
            highlightActiveSegment(video.currentTime);
        }
    });

    // Update duration display
    video.addEventListener('loadedmetadata', () => {
        document.getElementById('duration').textContent =
            formatDuration(video.duration);
    });
}

// Jump video to segment timestamp
function jumpToSegment(start, end) {
    const video = document.getElementById('editorVideo');
    video.currentTime = start;
    video.play();
}

// Highlight active segment based on video time
function highlightActiveSegment(currentTime) {
    const segments = document.querySelectorAll('.segment-item');

    segments.forEach(seg => {
        const start = parseFloat(seg.dataset.start);
        const end = parseFloat(seg.dataset.end);

        if (currentTime >= start && currentTime <= end) {
            seg.classList.add('active');
            // Scroll into view if needed
            seg.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else {
            seg.classList.remove('active');
        }
    });
}

// Save caption changes
async function saveCaptionChanges() {
    if (!currentClipId || !currentJobId) {
        showNotification('No clip to save', 'error');
        return;
    }

    // Collect updated segments
    const updatedSegments = [];
    const segmentElements = document.querySelectorAll('.segment-item');

    segmentElements.forEach(el => {
        const textarea = el.querySelector('.segment-text');
        updatedSegments.push({
            start: parseFloat(el.dataset.start),
            end: parseFloat(el.dataset.end),
            text: textarea.value
        });
    });

    try {
        const response = await fetch(`/api/clips/${currentJobId}/${currentClipId}/caption`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ segments: updatedSegments })
        });

        const data = await response.json();

        if (data.success) {
            showNotification('Caption saved successfully!', 'success');

            // Update original texts and remove changed indicators
            updatedSegments.forEach((seg, index) => {
                originalSegmentTexts.set(index, seg.text);
            });
            document.querySelectorAll('.segment-text').forEach(el => {
                el.classList.remove('changed');
            });

            // Reload clips to update edited status
            await loadClips();
        } else {
            showNotification(data.error || 'Failed to save', 'error');
        }

    } catch (error) {
        console.error('Error saving caption:', error);
        showNotification('Failed to save caption', 'error');
    }
}

// Back to clips selection
function backToClips() {
    // Pause video
    const video = document.getElementById('editorVideo');
    video.pause();
    video.src = '';

    // Hide editor
    document.getElementById('clipEditSection').style.display = 'none';

    // Show clips selection
    document.getElementById('clipsSelectionSection').style.display = 'block';

    // Reset state
    currentClipId = null;
    currentSegments = [];
    originalSegmentTexts.clear();
}

// Display clips
function displayClips(clips) {
    showSection('resultsSection');

    const clipsCount = document.getElementById('clipsCount');
    const clipsContainer = document.getElementById('clipsContainer');

    clipsCount.textContent = `${clips.length} clips generated`;
    clipsContainer.innerHTML = '';

    clips.forEach(clip => {
        const clipCard = createClipCard(clip);
        clipsContainer.appendChild(clipCard);
    });
}

// Create clip card element
function createClipCard(clip) {
    const card = document.createElement('div');
    card.className = 'clip-card';

    // Format duration
    const duration = formatDuration(clip.duration);

    // Create speakers text
    const speakers = clip.speakers && clip.speakers.length > 0
        ? clip.speakers.join(', ')
        : 'Unknown';

    // Create format buttons
    let formatButtons = '';
    if (clip.files) {
        for (const [ratio, filepath] of Object.entries(clip.files)) {
            const filename = filepath.split('/').pop();
            formatButtons += `
                <button class="format-btn" onclick="downloadClip('${currentJobId}', '${filename}')">
                    ${ratio} 📥
                </button>
            `;
        }
    }

    card.innerHTML = `
        <div class="clip-header">
            <div class="clip-title">Clip ${clip.clip_id}</div>
            <div class="clip-quality">${(clip.quality_score * 10).toFixed(1)}/10</div>
        </div>
        <div class="clip-duration">${duration} • ${clip.reason}</div>
        <div class="clip-text">${clip.text.substring(0, 150)}${clip.text.length > 150 ? '...' : ''}</div>
        <div class="clip-speakers">🎙️ Speakers: ${speakers}</div>
        <div class="clip-formats">
            <h4>Available Formats:</h4>
            <div class="format-buttons">
                ${formatButtons}
            </div>
        </div>
    `;

    return card;
}

// Format duration (seconds to MM:SS)
function formatDuration(seconds) {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, '0')}`;
}

// Download clip
function downloadClip(jobId, filename) {
    const url = `/download/${jobId}/${filename}`;
    window.open(url, '_blank');
}

// Show section
function showSection(sectionId) {
    const sections = ['progressSection', 'transcriptSection', 'resultsSection'];
    sections.forEach(id => {
        const section = document.getElementById(id);
        if (id === sectionId) {
            section.style.display = 'block';
        }
    });
}

// Reset UI
function resetUI() {
    currentJobId = null;
    selectedFile = null;
    if (statusCheckInterval) {
        clearInterval(statusCheckInterval);
    }

    const sections = ['progressSection', 'transcriptSection', 'resultsSection', 'clipsSelectionSection'];
    sections.forEach(id => {
        document.getElementById(id).style.display = 'none';
    });

    // Reset file upload UI
    const uploadPlaceholder = document.getElementById('uploadPlaceholder');
    const uploadReady = document.getElementById('uploadReady');
    const processButtonArea = document.getElementById('processButtonArea');
    const processBtn = document.getElementById('processBtn');

    if (uploadPlaceholder) uploadPlaceholder.style.display = 'block';
    if (uploadReady) uploadReady.style.display = 'none';
    if (processButtonArea) processButtonArea.style.display = 'none';
    if (processBtn) {
        processBtn.disabled = false;
        processBtn.textContent = '🚀 Start Processing';
    }

    updateProgress(0, 'Idle');
}

// Show notification
function showNotification(message, type = 'info') {
    // Create notification element if it doesn't exist
    let notification = document.getElementById('notification');
    if (!notification) {
        notification = document.createElement('div');
        notification.id = 'notification';
        notification.className = 'notification';
        document.body.appendChild(notification);
    }

    notification.textContent = message;
    notification.className = `notification ${type}`;
    notification.style.display = 'block';

    // Auto-hide after 3 seconds
    setTimeout(() => {
        notification.style.display = 'none';
    }, 3000);
}
