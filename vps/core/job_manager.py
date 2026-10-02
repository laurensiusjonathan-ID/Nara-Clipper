"""
Job Manager Service
Handles job creation, initialization, and directory structure management.

Story 1.1 - AC5: Job Creation
"""

import os
from datetime import datetime, timezone
from typing import Dict, Optional

import config
from core.utils import save_json, logger


def create_job(source_type: str, source: str, channel: Optional[str] = None, title: Optional[str] = None) -> Dict:
    """
    Create a new job with proper initialization.

    Args:
        source_type: 'file' or 'url'
        source: Filename or URL
        channel: Optional channel name for job ID
        title: Optional title for job ID

    Returns:
        Job metadata dict with job_id
    """
    # Vendored edit #2 (Task 10): root's lazy `from main import generate_job_id` resolves
    # to the root-only main.py; in vps/ the generator lives in main_pipeline.py.
    from main_pipeline import generate_job_id
    job_id = generate_job_id(channel=channel, title=title)


    # Initialize job directory structure
    job_dir = os.path.join(config.TEMP_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)

    # Create subdirectories
    subdirs = ['clips', 'edits']
    for subdir in subdirs:
        os.makedirs(os.path.join(job_dir, subdir), exist_ok=True)

    # Initialize metadata
    metadata = {
        'job_id': job_id,
        'source_type': source_type,
        'source': source,
        'created_at': datetime.now().isoformat(),
        'state': 'QUEUED',  # Initial state for Story 1.2
        'status': 'created',  # Keep for backward compatibility
        'progress': 0,
        'message': config.STATUS_MESSAGES.get('QUEUED', 'Job created')
    }

    # Save metadata.json
    save_json(os.path.join(job_dir, 'metadata.json'), metadata)

    logger.info(f"Job created: {job_id} ({source_type}: {source})")

    return metadata


def get_job_dir(job_id: str) -> str:
    """Get job directory path."""
    return os.path.join(config.TEMP_DIR, job_id)


def get_job_metadata(job_id: str) -> Dict:
    """Get job metadata from file."""
    from core.utils import load_json
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')
    if os.path.exists(metadata_path):
        return load_json(metadata_path)
    return {}


def update_job_metadata(job_id: str, updates: Dict) -> None:
    """
    Update job metadata file.

    Args:
        job_id: Job identifier
        updates: Dict of fields to update
    """
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')

    if os.path.exists(metadata_path):
        from core.utils import load_json
        metadata = load_json(metadata_path)
        metadata.update(updates)
        save_json(metadata_path, metadata)


# ============================================================
# STATE MACHINE HELPERS (Story 1.2)
# ============================================================

def can_transition(from_state: str, to_state: str) -> bool:
    """
    Check if state transition is valid.

    Args:
        from_state: Current state
        to_state: Target state

    Returns:
        True if transition is valid, False otherwise
    """
    return to_state in config.VALID_TRANSITIONS.get(from_state, [])


def transition_job_state(job_id: str, new_state: str, error: str = None) -> None:
    """
    Transition job to new state with validation.

    Args:
        job_id: Job identifier
        new_state: Target state
        error: Optional error message (for FAILED state)

    Raises:
        ValueError: If transition is invalid
    """
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')

    if not os.path.exists(metadata_path):
        raise ValueError(f"Job {job_id} not found")

    from core.utils import load_json
    metadata = load_json(metadata_path)

    current_state = metadata.get('state', metadata.get('status', 'QUEUED'))

    # Validate transition
    if not can_transition(current_state, new_state):
        raise ValueError(
            f"Invalid state transition: {current_state} -> {new_state}"
        )

    # Update metadata
    updates = {
        'state': new_state,
        'message': config.STATUS_MESSAGES.get(new_state, ''),
        'updated_at': datetime.now().isoformat()
    }

    if error:
        updates['error'] = error

    update_job_metadata(job_id, updates)
    logger.info(f"Job {job_id} transitioned: {current_state} -> {new_state}")


def force_job_state(job_id: str, new_state: str) -> None:
    """
    Force job to a specific state without validation.
    Used for reprocessing jobs that are already COMPLETED/FAILED.

    Args:
        job_id: Job identifier
        new_state: Target state
    """
    job_dir = get_job_dir(job_id)
    metadata_path = os.path.join(job_dir, 'metadata.json')

    if not os.path.exists(metadata_path):
        raise ValueError(f"Job {job_id} not found")

    from core.utils import load_json
    metadata = load_json(metadata_path)
    current_state = metadata.get('state', 'QUEUED')

    updates = {
        'state': new_state,
        'message': config.STATUS_MESSAGES.get(new_state, ''),
        'updated_at': datetime.now().isoformat()
    }

    update_job_metadata(job_id, updates)
    logger.info(f"Job {job_id} forced: {current_state} -> {new_state}")


def calculate_overall_progress(state: str, phase_progress: int) -> int:
    """
    Calculate overall progress across all phases.

    Args:
        state: Current job state
        phase_progress: Progress within current phase (0-100)

    Returns:
        Overall progress percentage (0-100)
    """
    if state not in config.PHASE_WEIGHTS:
        # QUEUED, COMPLETED, FAILED states
        if state == 'COMPLETED':
            return 100
        return 0

    # Calculate completed phases weight
    phase_order = ['TRANSCRIBING', 'ANALYZING', 'CLIPPING', 'COMPOSING']
    current_index = phase_order.index(state)

    completed_weight = sum([
        config.PHASE_WEIGHTS[phase]
        for phase in phase_order[:current_index]
    ])

    # Add current phase contribution
    current_weight = config.PHASE_WEIGHTS[state] * (phase_progress / 100.0)

    overall = (completed_weight + current_weight) * 100
    return int(overall)


def calculate_eta(started_at: datetime, overall_progress: int) -> int:
    """
    Calculate estimated time to completion.

    Args:
        started_at: Job start datetime
        overall_progress: Overall progress percentage (0-100)

    Returns:
        Estimated remaining seconds, or None if cannot calculate
    """
    if overall_progress == 0:
        return None

    elapsed = datetime.now(timezone.utc) - started_at
    elapsed_seconds = elapsed.total_seconds()

    # Estimate total time based on progress
    estimated_total_seconds = elapsed_seconds / (overall_progress / 100.0)
    remaining_seconds = estimated_total_seconds - elapsed_seconds

    return int(remaining_seconds)
