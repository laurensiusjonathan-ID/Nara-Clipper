"""
Batch Manager Service
Handles batch processing of multiple URLs with GPU resource locking.
"""

import os
import threading
import uuid
import time
import shutil
from datetime import datetime
from typing import Dict, List, Optional, Callable
from enum import Enum

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

import config
from core.utils import logger, save_json, load_json

# Resource thresholds
MIN_MEMORY_MB = 500  # Minimum 500MB free memory
MIN_DISK_GB = 2  # Minimum 2GB free disk space
RESOURCE_CHECK_INTERVAL = 5  # Seconds to wait between resource checks


class BatchStatus(Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class JobStage(Enum):
    QUEUED = "QUEUED"
    DOWNLOADING = "DOWNLOADING"
    TRANSCRIBING = "TRANSCRIBING"
    ANALYZING = "ANALYZING"
    COMPOSING = "COMPOSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class BatchManager:
    """
    Manages batch processing of multiple URL jobs with resource locking.

    Key features:
    - GPU lock for TRANSCRIBING stage (only 1 job at a time)
    - Semaphores for ANALYZING and COMPOSING (max 2 concurrent)
    - Parallel downloads (no limit)
    - Skip failed jobs and continue
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self._initialized = True

        # Current batch tracking
        self.current_batch_id: Optional[str] = None
        self.batch_jobs: Dict[str, List[str]] = {}  # batch_id -> [job_ids]
        self.pending_urls: List[Dict] = []  # URLs waiting to be added to batch

        # Resource locks
        self.gpu_lock = threading.Lock()  # Only 1 job in TRANSCRIBING
        self.analyzing_semaphore = threading.Semaphore(2)  # Max 2 in ANALYZING
        self.composing_semaphore = threading.Semaphore(2)  # Max 2 in COMPOSING

        # Batch state
        self.batch_status: Dict[str, BatchStatus] = {}
        self.current_gpu_job: Optional[str] = None

        # Processing callbacks
        self._process_callback: Optional[Callable] = None

        # Ensure batches directory exists
        self.batches_dir = os.path.join(config.TEMP_DIR, "batches")
        os.makedirs(self.batches_dir, exist_ok=True)

        logger.info("BatchManager initialized")

    def set_process_callback(self, callback: Callable):
        """Set callback function for processing jobs."""
        self._process_callback = callback

    def add_url(self, url: str, language: str = None, speakers: int = None) -> Dict:
        """
        Add URL to pending batch queue.

        Args:
            url: Video URL
            language: Whisper language code (e.g., 'id', 'en')
            speakers: Number of speakers to detect

        Returns:
            Dict with temp_id and url info
        """
        temp_id = str(uuid.uuid4())[:8]
        url_entry = {
            "temp_id": temp_id,
            "url": url,
            "added_at": datetime.now().isoformat(),
            "status": "pending",
            "language": language,
            "speakers": speakers
        }
        self.pending_urls.append(url_entry)
        logger.info(f"URL added to batch queue: {url[:50]}...")
        return url_entry

    def remove_url(self, temp_id: str) -> bool:
        """
        Remove URL from pending batch queue.

        Args:
            temp_id: Temporary ID of URL entry

        Returns:
            True if removed, False if not found
        """
        for i, entry in enumerate(self.pending_urls):
            if entry["temp_id"] == temp_id:
                self.pending_urls.pop(i)
                logger.info(f"URL removed from batch queue: {temp_id}")
                return True
        return False

    def get_pending_urls(self) -> List[Dict]:
        """Get list of pending URLs."""
        return self.pending_urls.copy()

    def clear_pending(self):
        """Clear all pending URLs."""
        self.pending_urls = []
        logger.info("Pending URLs cleared")

    def create_batch(self, job_ids: List[str]) -> str:
        """
        Create a new batch from job IDs.

        Args:
            job_ids: List of job IDs to include

        Returns:
            batch_id
        """
        batch_id = f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        self.current_batch_id = batch_id
        self.batch_jobs[batch_id] = job_ids
        self.batch_status[batch_id] = BatchStatus.PENDING

        # Save batch index file
        batch_data = {
            "batch_id": batch_id,
            "created_at": datetime.now().isoformat(),
            "jobs": job_ids,
            "status": BatchStatus.PENDING.value,
            "current_gpu_job": None
        }

        batch_file = os.path.join(self.batches_dir, f"{batch_id}.json")
        save_json(batch_file, batch_data)

        logger.info(f"Batch created: {batch_id} with {len(job_ids)} jobs")
        return batch_id

    def start_batch(self, create_job_func: Callable, download_and_process_func: Callable, item_settings: List[Dict] = None) -> Dict:
        """
        Start batch processing from pending URLs.

        Args:
            create_job_func: Function to create job (from job_manager)
            download_and_process_func: Function to process job
            item_settings: List of per-item settings [{temp_id, language, speakers}, ...]

        Returns:
            Dict with batch_id and job_ids
        """
        if not self.pending_urls:
            return {"error": "No URLs in queue"}

        if self.current_batch_id and self.batch_status.get(self.current_batch_id) == BatchStatus.RUNNING:
            return {"error": "Batch already running"}

        # Apply per-item settings if provided
        if item_settings:
            settings_map = {s['temp_id']: s for s in item_settings}
            for url_entry in self.pending_urls:
                if url_entry['temp_id'] in settings_map:
                    item = settings_map[url_entry['temp_id']]
                    url_entry['language'] = item.get('language')
                    url_entry['speakers'] = item.get('speakers')

        # Create jobs for all pending URLs
        # First, get video info for each URL to support new job ID format
        from services.downloader import VideoDownloader
        temp_downloader = VideoDownloader()

        job_ids = []
        job_url_map = {}
        job_settings_map = {}

        for url_entry in self.pending_urls:
            url = url_entry["url"]

            # Get video info for channel/title
            try:
                video_info = temp_downloader.get_video_info(url)
                channel = video_info.get('uploader', '')
                title = video_info.get('title', '')
            except Exception as e:
                logger.warning(f"Could not get video info for {url}: {e}")
                channel = ''
                title = ''

            job_metadata = create_job_func('url', url, channel=channel, title=title)
            job_id = job_metadata['job_id']
            job_ids.append(job_id)
            job_url_map[job_id] = url
            job_settings_map[job_id] = {
                'language': url_entry.get('language'),
                'speakers': url_entry.get('speakers')
            }

            # Update job metadata with batch info, source URL, and video info
            self._update_job_for_batch(job_id, url, url_entry.get('language'), url_entry.get('speakers'))
            from services.job_manager import update_job_metadata
            update_job_metadata(job_id, {
                'source_channel': channel,
                'video_title': title
            })

        # Create batch
        batch_id = self.create_batch(job_ids)
        self.batch_status[batch_id] = BatchStatus.RUNNING

        # Clear pending URLs
        self.pending_urls = []

        # Start batch processing thread
        thread = threading.Thread(
            target=self._run_batch,
            args=(batch_id, job_url_map, download_and_process_func)
        )
        thread.daemon = True
        thread.start()

        logger.info(f"Batch {batch_id} started with {len(job_ids)} jobs")

        return {
            "batch_id": batch_id,
            "job_ids": job_ids,
            "status": "started"
        }

    def _update_job_for_batch(self, job_id: str, url: str, language: str = None, speakers: int = None):
        """Update job metadata with batch info and per-video settings."""
        from services.job_manager import update_job_metadata

        # Determine source type from URL
        source_type = "unknown"
        if "youtube.com" in url or "youtu.be" in url:
            source_type = "youtube"
        elif "tiktok.com" in url:
            source_type = "tiktok"
        elif "instagram.com" in url:
            source_type = "instagram"

        metadata_update = {
            "batch_id": self.current_batch_id,
            "source_url": url,
            "source_type": source_type,
            "stage_progress": 0
        }

        # Add per-video settings if provided
        if language:
            metadata_update["whisper_language"] = language
        if speakers:
            metadata_update["max_speakers"] = speakers

        update_job_metadata(job_id, metadata_update)

    def _run_batch(self, batch_id: str, job_url_map: Dict[str, str], process_func: Callable):
        """
        Run batch processing with resource management.

        Processing flow:
        1. Start all downloads in parallel (no lock needed)
        2. GPU lock for TRANSCRIBING (1 at a time)
        3. Release GPU lock after TRANSCRIBING, next job can start
        4. ANALYZING and COMPOSING can overlap
        """
        job_ids = list(job_url_map.keys())
        job_status: Dict[str, str] = {jid: "pending" for jid in job_ids}
        downloaded_jobs: Dict[str, str] = {}  # job_id -> video_path

        logger.info(f"Starting batch {batch_id} processing with {len(job_ids)} jobs")

        # Update batch file
        self._update_batch_file(batch_id, {"status": BatchStatus.RUNNING.value})

        # ============================================================
        # PHASE 1: Parallel Downloads
        # ============================================================
        logger.info("Phase 1: Starting parallel downloads...")
        download_threads: Dict[str, threading.Thread] = {}
        download_results: Dict[str, dict] = {}  # job_id -> {success, video_path, error}

        def download_job(job_id: str, url: str):
            """Download a single job (runs in thread)."""
            try:
                from services.downloader import VideoDownloader
                from services.job_manager import update_job_metadata

                downloader = VideoDownloader()

                # Update state to DOWNLOADING
                update_job_metadata(job_id, {
                    'state': 'DOWNLOADING',
                    'message': 'Mengunduh video...',
                    'stage_progress': 0
                })

                # Get video info for source channel
                video_info = downloader.get_video_info(url)
                source_channel = video_info.get('uploader', '')

                # Download video
                video_path = downloader.download(url, filename=job_id)

                # Update metadata
                update_job_metadata(job_id, {
                    'source_channel': source_channel,
                    'stage_progress': 100
                })

                download_results[job_id] = {
                    'success': True,
                    'video_path': video_path,
                    'source_channel': source_channel
                }
                logger.info(f"Job {job_id}: Download completed")

            except Exception as e:
                logger.error(f"Job {job_id}: Download failed - {e}")
                download_results[job_id] = {
                    'success': False,
                    'error': str(e)
                }

        # Start all downloads in parallel
        for job_id in job_ids:
            url = job_url_map[job_id]
            thread = threading.Thread(target=download_job, args=(job_id, url))
            thread.daemon = True
            download_threads[job_id] = thread
            thread.start()

        # Wait for all downloads to complete
        for job_id, thread in download_threads.items():
            thread.join()

        # Collect successful downloads
        for job_id, result in download_results.items():
            if result.get('success'):
                downloaded_jobs[job_id] = result['video_path']
            else:
                job_status[job_id] = "failed"
                # Mark job as failed
                from services.job_manager import update_job_metadata
                update_job_metadata(job_id, {
                    'state': 'FAILED',
                    'error': result.get('error', 'Download failed')
                })

        logger.info(f"Phase 1 complete: {len(downloaded_jobs)}/{len(job_ids)} downloads successful")

        # ============================================================
        # PHASE 2: Pipelined Processing - GPU lock only for TRANSCRIBING
        # ============================================================
        logger.info("Phase 2: Starting pipelined processing...")

        processing_threads: Dict[str, threading.Thread] = {}

        def process_job_async(job_id: str, video_path: str):
            """Process a job in its own thread after acquiring GPU lock."""
            try:
                process_func(job_id, video_path, gpu_lock_callback=self._release_gpu_lock)
                job_status[job_id] = "completed"
            except Exception as e:
                logger.error(f"Job {job_id} processing failed: {e}")
                job_status[job_id] = "failed"
                from services.job_manager import update_job_metadata
                update_job_metadata(job_id, {
                    'state': 'FAILED',
                    'error': str(e)
                })
            finally:
                # Ensure lock is released on error
                if self.gpu_lock.locked() and self.current_gpu_job == job_id:
                    self._release_gpu_lock(job_id)

        for job_id in job_ids:
            if job_id not in downloaded_jobs:
                continue  # Skip failed downloads

            video_path = downloaded_jobs[job_id]

            # Resource check before starting new job
            resources = self.check_resources()
            if not resources['ok']:
                logger.info(f"Job {job_id}: Low resources, waiting... {resources['warnings']}")
                if not self.wait_for_resources(max_wait_seconds=300):
                    logger.warning(f"Job {job_id}: Resource timeout, proceeding anyway")

            # Acquire GPU lock (blocking) - this ensures only 1 job transcribes at a time
            logger.info(f"Job {job_id}: Waiting for GPU lock...")
            acquired = self.gpu_lock.acquire(timeout=300)  # 5 min timeout
            if not acquired:
                logger.error(f"Job {job_id}: GPU lock timeout, retrying...")
                self.gpu_lock.acquire()  # Block until available

            self.current_gpu_job = job_id
            self._update_batch_file(self.current_batch_id, {"current_gpu_job": job_id})
            logger.info(f"Job {job_id}: GPU lock acquired, starting processing in thread")

            # Start processing in a new thread - GPU lock will be released after TRANSCRIBING
            # This allows next job to acquire GPU lock while this job continues with ANALYZING/COMPOSING
            thread = threading.Thread(target=process_job_async, args=(job_id, video_path))
            thread.daemon = True
            processing_threads[job_id] = thread
            thread.start()

            # DON'T wait here - loop continues to next job which will block on gpu_lock.acquire()

        # Wait for all processing threads to complete
        for job_id, thread in processing_threads.items():
            thread.join()

        # Update batch status
        completed = sum(1 for s in job_status.values() if s == "completed")
        failed = sum(1 for s in job_status.values() if s == "failed")

        final_status = BatchStatus.COMPLETED
        self.batch_status[batch_id] = final_status

        self._update_batch_file(batch_id, {
            "status": final_status.value,
            "completed_at": datetime.now().isoformat(),
            "summary": {
                "total": len(job_ids),
                "completed": completed,
                "failed": failed
            }
        })

        logger.info(f"Batch {batch_id} completed: {completed}/{len(job_ids)} successful")

    def _process_job_with_lock(self, job_id: str, url: str, process_func: Callable):
        """
        Process a job with proper GPU locking.

        The GPU lock is held during DOWNLOADING and TRANSCRIBING stages.
        After TRANSCRIBING, lock is released so next job can start.
        """
        try:
            # Acquire GPU lock
            logger.info(f"Job {job_id}: Acquiring GPU lock...")
            self.gpu_lock.acquire()
            self.current_gpu_job = job_id

            self._update_batch_file(self.current_batch_id, {"current_gpu_job": job_id})
            logger.info(f"Job {job_id}: GPU lock acquired, starting processing")

            # Run the actual processing
            # Note: process_func should call release_gpu_lock() after TRANSCRIBING
            process_func(job_id, url, gpu_lock_callback=self._release_gpu_lock)

        except Exception as e:
            logger.error(f"Job {job_id} processing error: {e}")
            raise
        finally:
            # Ensure lock is released even on error
            if self.gpu_lock.locked() and self.current_gpu_job == job_id:
                self._release_gpu_lock(job_id)

    def _release_gpu_lock(self, job_id: str):
        """Release GPU lock after TRANSCRIBING stage."""
        if self.current_gpu_job == job_id and self.gpu_lock.locked():
            self.gpu_lock.release()
            self.current_gpu_job = None
            logger.info(f"Job {job_id}: GPU lock released")

            if self.current_batch_id:
                self._update_batch_file(self.current_batch_id, {"current_gpu_job": None})

    def acquire_analyzing_slot(self) -> bool:
        """Acquire slot for ANALYZING stage."""
        return self.analyzing_semaphore.acquire(timeout=30)

    def release_analyzing_slot(self):
        """Release slot for ANALYZING stage."""
        self.analyzing_semaphore.release()

    def acquire_composing_slot(self) -> bool:
        """Acquire slot for COMPOSING stage."""
        return self.composing_semaphore.acquire(timeout=30)

    def release_composing_slot(self):
        """Release slot for COMPOSING stage."""
        self.composing_semaphore.release()

    def check_resources(self) -> Dict:
        """
        Check available system resources (memory and disk).

        Returns:
            Dict with 'ok' bool and resource details
        """
        result = {
            'ok': True,
            'memory_mb': None,
            'disk_gb': None,
            'warnings': []
        }

        # Check memory
        if HAS_PSUTIL:
            try:
                mem = psutil.virtual_memory()
                available_mb = mem.available / (1024 * 1024)
                result['memory_mb'] = round(available_mb, 1)

                if available_mb < MIN_MEMORY_MB:
                    result['ok'] = False
                    result['warnings'].append(f'Low memory: {available_mb:.0f}MB (min: {MIN_MEMORY_MB}MB)')
            except Exception as e:
                logger.warning(f"Failed to check memory: {e}")

        # Check disk space
        try:
            disk = shutil.disk_usage(config.TEMP_DIR)
            free_gb = disk.free / (1024 * 1024 * 1024)
            result['disk_gb'] = round(free_gb, 1)

            if free_gb < MIN_DISK_GB:
                result['ok'] = False
                result['warnings'].append(f'Low disk: {free_gb:.1f}GB (min: {MIN_DISK_GB}GB)')
        except Exception as e:
            logger.warning(f"Failed to check disk: {e}")

        return result

    def wait_for_resources(self, max_wait_seconds: int = 300) -> bool:
        """
        Wait until resources are available.

        Args:
            max_wait_seconds: Maximum time to wait

        Returns:
            True if resources available, False if timeout
        """
        start_time = time.time()

        while True:
            resources = self.check_resources()

            if resources['ok']:
                return True

            elapsed = time.time() - start_time
            if elapsed >= max_wait_seconds:
                logger.warning(f"Resource wait timeout after {elapsed:.0f}s: {resources['warnings']}")
                return False

            logger.info(f"Waiting for resources: {resources['warnings']} (waited {elapsed:.0f}s)")
            time.sleep(RESOURCE_CHECK_INTERVAL)

    def _update_batch_file(self, batch_id: str, updates: Dict):
        """Update batch index file."""
        batch_file = os.path.join(self.batches_dir, f"{batch_id}.json")

        if os.path.exists(batch_file):
            data = load_json(batch_file)
            data.update(updates)
            save_json(batch_file, data)

    def get_batch_status(self, batch_id: str = None) -> Dict:
        """
        Get batch status.

        Args:
            batch_id: Specific batch ID, or None for current batch

        Returns:
            Batch status dict
        """
        bid = batch_id or self.current_batch_id

        if not bid:
            return {"status": "no_batch", "pending_count": len(self.pending_urls)}

        batch_file = os.path.join(self.batches_dir, f"{bid}.json")

        if os.path.exists(batch_file):
            data = load_json(batch_file)

            # Enrich with current job statuses
            job_statuses = []
            for job_id in data.get("jobs", []):
                job_status = self._get_job_status(job_id)
                job_statuses.append(job_status)

            data["job_statuses"] = job_statuses
            return data

        return {"status": "not_found", "batch_id": bid}

    def _get_job_status(self, job_id: str) -> Dict:
        """Get individual job status for batch display."""
        from services.job_manager import get_job_dir

        job_dir = get_job_dir(job_id)
        metadata_path = os.path.join(job_dir, "metadata.json")

        if os.path.exists(metadata_path):
            metadata = load_json(metadata_path)
            return {
                "job_id": job_id,
                "source_url": metadata.get("source_url", metadata.get("source", "")),
                "state": metadata.get("state", "QUEUED"),
                "stage_progress": metadata.get("stage_progress", 0),
                "overall_progress": metadata.get("overall_progress", 0),
                "message": metadata.get("message", ""),
                "error": metadata.get("error")
            }

        return {
            "job_id": job_id,
            "state": "UNKNOWN",
            "stage_progress": 0
        }

    def is_batch_running(self) -> bool:
        """Check if a batch is currently running."""
        if not self.current_batch_id:
            return False
        return self.batch_status.get(self.current_batch_id) == BatchStatus.RUNNING


# Singleton instance
batch_manager = BatchManager()
