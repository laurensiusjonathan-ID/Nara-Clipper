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

// Supported video formats and max file size
const SUPPORTED_FORMATS = ['mp4', 'mov', 'avi', 'mkv', 'webm'];
const MAX_FILE_SIZE = 5 * 1024 * 1024 * 1024; // 5GB

// Initialize on page load
document.addEventListener('DOMContentLoaded', function() {
    setupFileUpload();
    setupDragAndDrop();
});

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
        tabButtons[0].classList.add('active');
        tabButtons[1].classList.remove('active');
    } else {
        fileTab.classList.remove('active');
        urlTab.classList.add('active');
        tabButtons[0].classList.remove('active');
        tabButtons[1].classList.add('active');
    }
}

// Setup file upload
function setupFileUpload() {
    const fileInput = document.getElementById('fileInput');
    fileInput.addEventListener('change', function(e) {
        const file = e.target.files[0];
        if (file) {
            uploadFile(file);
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
            uploadFile(files[0]);
        }
    });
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

// Start progress monitoring
function startProgressMonitoring() {
    // Clear any existing interval
    if (statusCheckInterval) {
        clearInterval(statusCheckInterval);
    }

    // Check status every 1 second
    statusCheckInterval = setInterval(checkStatus, 1000);
    checkStatus(); // Check immediately
}

// Check job status
async function checkStatus() {
    if (!currentJobId) return;

    try {
        const response = await fetch(`/api/status/${currentJobId}`);
        const data = await response.json();

        console.log('Status:', data);

        // Update UI based on status
        updateProgress(data.progress, data.message);

        // Handle different states
        if (data.status === 'complete') {
            clearInterval(statusCheckInterval);
            loadClips();
        } else if (data.status === 'error') {
            clearInterval(statusCheckInterval);
            alert('Error: ' + data.message);
            resetUI();
        }

    } catch (error) {
        console.error('Status check error:', error);
    }
}

// Update progress bar
function updateProgress(percent, message) {
    const progressFill = document.getElementById('progressFill');
    const progressPercent = document.getElementById('progressPercent');
    const statusText = document.getElementById('statusText');

    progressFill.style.width = percent + '%';
    progressPercent.textContent = percent + '%';
    statusText.textContent = message;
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
            displayClipsGrid(allClips);

            // Show clips selection section
            document.getElementById('clipsSelectionSection').style.display = 'block';
            document.getElementById('clipsSelectionSection').scrollIntoView({ behavior: 'smooth' });
        } else {
            displayClips(data);
        }

    } catch (error) {
        console.error('Load clips error:', error);
        alert('Failed to load clips: ' + error.message);
    }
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
                <span class="clip-time">🕐 ${formatTime(clip.start)} - ${formatTime(clip.end)}</span>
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

// Format time in seconds to MM:SS
function formatTime(seconds) {
    return formatDuration(seconds);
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
                [${formatTime(seg.start)} - ${formatTime(seg.end)}]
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
            formatTime(video.currentTime);

        // Auto-highlight active segment
        if (syncToggle.checked) {
            highlightActiveSegment(video.currentTime);
        }
    });

    // Update duration display
    video.addEventListener('loadedmetadata', () => {
        document.getElementById('duration').textContent =
            formatTime(video.duration);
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
    if (statusCheckInterval) {
        clearInterval(statusCheckInterval);
    }

    const sections = ['progressSection', 'transcriptSection', 'resultsSection', 'clipsSelectionSection'];
    sections.forEach(id => {
        document.getElementById(id).style.display = 'none';
    });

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
