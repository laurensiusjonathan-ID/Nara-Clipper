# tests/test_video_input.py
"""
Tests for Story 1.1: Video Input (Local File & URL)
Tests file upload validation, URL download, and job creation
"""
import pytest
import os
import io
import json
from unittest.mock import patch, MagicMock

# Import the Flask app for testing
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app
import config


@pytest.fixture
def client():
    """Create test client"""
    app.config['TESTING'] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def sample_video_bytes():
    """Create minimal valid video file bytes (mock)"""
    # Create a minimal file that represents a video
    # In real tests, this would be actual video bytes
    return b'\x00\x00\x00\x1c\x66\x74\x79\x70\x69\x73\x6f\x6d' + b'\x00' * 100


# =============================================================================
# AC1: Local File Upload via File Picker - Format Validation
# =============================================================================

class TestFileFormatValidation:
    """Test AC1 & AC4: File format validation"""

    def test_upload_mp4_format_accepted(self, client, sample_video_bytes):
        """AC1: MP4 format should be accepted"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.mp4')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        # Should succeed (200) or at least not reject for format
        assert response.status_code in [200, 202]
        json_data = response.get_json()
        assert 'job_id' in json_data

    def test_upload_mov_format_accepted(self, client, sample_video_bytes):
        """AC1: MOV format should be accepted"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.mov')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code in [200, 202]

    def test_upload_avi_format_accepted(self, client, sample_video_bytes):
        """AC1: AVI format should be accepted"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.avi')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code in [200, 202]

    def test_upload_mkv_format_accepted(self, client, sample_video_bytes):
        """AC1: MKV format should be accepted"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.mkv')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code in [200, 202]

    def test_upload_webm_format_accepted(self, client, sample_video_bytes):
        """AC1: WebM format should be accepted"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.webm')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code in [200, 202]

    def test_upload_unsupported_format_rejected(self, client, sample_video_bytes):
        """AC1: Unsupported formats should be rejected with clear error"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.txt')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data
        # Should mention unsupported format in error message
        assert 'format' in json_data['error'].lower() or 'supported' in json_data['error'].lower()

    def test_upload_exe_format_rejected(self, client, sample_video_bytes):
        """AC1: Executable files should be rejected"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'malicious.exe')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data


# =============================================================================
# AC1 & AC4: File Size Validation
# =============================================================================

class TestFileSizeValidation:
    """Test AC1 & AC4: File size validation (max 5GB)"""

    def test_upload_file_within_size_limit_accepted(self, client):
        """AC1: Files under 5GB should be accepted"""
        # Create small file (100 bytes)
        small_file = b'\x00' * 100
        data = {
            'video': (io.BytesIO(small_file), 'small_video.mp4')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        # Should not fail due to size
        assert response.status_code in [200, 202, 400]  # 400 only if format validation fails
        if response.status_code == 400:
            json_data = response.get_json()
            # If it fails, it should NOT be because of size
            assert 'size' not in json_data.get('error', '').lower()

    def test_size_validation_function_rejects_large_files(self):
        """AC1: validate_file_size should reject files over 5GB"""
        from services.validators import validate_file_size

        # Test 6GB file
        error = validate_file_size(6 * 1024**3, 5 * 1024**3)
        assert error is not None
        assert 'exceeds' in error.lower()

        # Test 5GB file (exactly at limit) should pass
        error = validate_file_size(5 * 1024**3, 5 * 1024**3)
        assert error is None

        # Test 4GB file should pass
        error = validate_file_size(4 * 1024**3, 5 * 1024**3)
        assert error is None

    def test_size_validation_error_message_is_clear(self):
        """AC4: Size exceeded error should be user-friendly"""
        from services.validators import validate_file_size

        error = validate_file_size(6 * 1024**3, 5 * 1024**3)
        assert error is not None
        # Should mention size in human-readable format
        assert 'GB' in error


# =============================================================================
# AC4: Input Validation Error Messages
# =============================================================================

class TestErrorMessages:
    """Test AC4: User-friendly error messages"""

    def test_no_file_provided_error(self, client):
        """AC4: Missing file should return clear error"""
        response = client.post('/api/upload',
                               data={},
                               content_type='multipart/form-data')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data
        assert json_data['error'] != ''  # Should not be empty

    def test_empty_filename_error(self, client):
        """AC4: Empty filename should return clear error"""
        data = {
            'video': (io.BytesIO(b''), '')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data


# =============================================================================
# AC3: URL Download
# =============================================================================

class TestURLDownload:
    """Test AC3: URL download functionality"""

    def test_valid_youtube_url_accepted(self, client):
        """AC3: Valid YouTube URL should start download"""
        response = client.post('/api/download-video',
                               json={'url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'},
                               content_type='application/json')

        assert response.status_code == 200
        json_data = response.get_json()
        assert 'job_id' in json_data

    def test_no_url_provided_error(self, client):
        """AC3 & AC4: Missing URL should return clear error"""
        response = client.post('/api/download-video',
                               json={},
                               content_type='application/json')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data

    def test_invalid_url_format_rejected(self, client):
        """AC4: Invalid URL format should be rejected"""
        response = client.post('/api/download-video',
                               json={'url': 'not-a-valid-url'},
                               content_type='application/json')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data
        assert 'url' in json_data['error'].lower() or 'invalid' in json_data['error'].lower()

    def test_url_must_be_http_or_https(self, client):
        """AC4: URL must start with http:// or https://"""
        response = client.post('/api/download-video',
                               json={'url': 'ftp://example.com/video.mp4'},
                               content_type='application/json')

        assert response.status_code == 400
        json_data = response.get_json()
        assert 'error' in json_data


# =============================================================================
# AC5: Job Creation
# =============================================================================

class TestJobCreation:
    """Test AC5: Job creation and management"""

    def test_upload_returns_job_id(self, client, sample_video_bytes):
        """AC5: Successful upload should return job_id"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.mp4')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        if response.status_code == 200:
            json_data = response.get_json()
            assert 'job_id' in json_data
            assert json_data['job_id'] is not None
            assert len(json_data['job_id']) > 0

    def test_job_id_is_unique(self, client, sample_video_bytes):
        """AC5: Each upload should get unique job_id"""
        data1 = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video1.mp4')
        }
        data2 = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video2.mp4')
        }

        response1 = client.post('/api/upload',
                                data=data1,
                                content_type='multipart/form-data')
        response2 = client.post('/api/upload',
                                data=data2,
                                content_type='multipart/form-data')

        if response1.status_code == 200 and response2.status_code == 200:
            job_id1 = response1.get_json().get('job_id')
            job_id2 = response2.get_json().get('job_id')
            assert job_id1 != job_id2

    def test_job_status_available_after_upload(self, client, sample_video_bytes):
        """AC5: Job status should be retrievable after upload"""
        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.mp4')
        }
        upload_response = client.post('/api/upload',
                                      data=data,
                                      content_type='multipart/form-data')

        if upload_response.status_code == 200:
            job_id = upload_response.get_json().get('job_id')

            # Check status endpoint
            status_response = client.get(f'/api/status/{job_id}')
            assert status_response.status_code == 200

            status_data = status_response.get_json()
            assert 'status' in status_data

    def test_download_returns_job_id(self, client):
        """AC5: Successful URL download should return job_id"""
        response = client.post('/api/download-video',
                               json={'url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'},
                               content_type='application/json')

        if response.status_code == 200:
            json_data = response.get_json()
            assert 'job_id' in json_data
            assert json_data['job_id'] is not None


# =============================================================================
# AC5: Job Directory Structure
# =============================================================================

class TestJobDirectoryStructure:
    """Test AC5: Job directory initialization"""

    def test_create_job_initializes_directory(self):
        """AC5: create_job should create temp/{job_id}/ directory"""
        from services.job_manager import create_job, get_job_dir
        import shutil

        metadata = create_job('file', 'test_video.mp4')
        job_id = metadata['job_id']
        job_dir = get_job_dir(job_id)

        try:
            # Verify directory exists
            assert os.path.isdir(job_dir)

            # Verify subdirectories exist
            assert os.path.isdir(os.path.join(job_dir, 'clips'))
            assert os.path.isdir(os.path.join(job_dir, 'edits'))
        finally:
            # Cleanup
            if os.path.exists(job_dir):
                shutil.rmtree(job_dir)

    def test_create_job_creates_metadata_json(self):
        """AC5: metadata.json should be initialized in job directory"""
        from services.job_manager import create_job, get_job_dir
        import shutil

        metadata = create_job('url', 'https://youtube.com/watch?v=test')
        job_id = metadata['job_id']
        job_dir = get_job_dir(job_id)

        try:
            metadata_path = os.path.join(job_dir, 'metadata.json')

            # Verify metadata.json exists
            assert os.path.exists(metadata_path)

            # Verify content
            with open(metadata_path, 'r') as f:
                saved_metadata = json.load(f)

            assert saved_metadata['job_id'] == job_id
            assert saved_metadata['source_type'] == 'url'
            assert 'created_at' in saved_metadata
        finally:
            # Cleanup
            if os.path.exists(job_dir):
                shutil.rmtree(job_dir)

    def test_job_id_is_uuid_format(self):
        """AC5: job_id should be a valid UUID"""
        from services.job_manager import create_job
        import shutil
        import re

        metadata = create_job('file', 'test.mp4')
        job_id = metadata['job_id']

        try:
            # UUID format: 8-4-4-4-12 hex characters
            uuid_pattern = re.compile(
                r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'
            )
            assert uuid_pattern.match(job_id)
        finally:
            # Cleanup
            job_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'temp', job_id)
            if os.path.exists(job_dir):
                shutil.rmtree(job_dir)

    def test_upload_endpoint_creates_job_directory(self, client, sample_video_bytes):
        """AC5: Upload endpoint should create temp/{job_id}/ directory structure"""
        import shutil

        data = {
            'video': (io.BytesIO(sample_video_bytes), 'test_video.mp4')
        }
        response = client.post('/api/upload',
                               data=data,
                               content_type='multipart/form-data')

        if response.status_code == 200:
            job_id = response.get_json().get('job_id')
            job_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'temp', job_id)

            try:
                # Verify job directory was created
                assert os.path.isdir(job_dir), f"Job directory {job_dir} should exist"
                # Verify subdirectories
                assert os.path.isdir(os.path.join(job_dir, 'clips')), "clips subdirectory should exist"
                assert os.path.isdir(os.path.join(job_dir, 'edits')), "edits subdirectory should exist"
                # Verify metadata.json
                metadata_path = os.path.join(job_dir, 'metadata.json')
                assert os.path.exists(metadata_path), "metadata.json should exist"
            finally:
                # Cleanup
                if os.path.exists(job_dir):
                    shutil.rmtree(job_dir)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
