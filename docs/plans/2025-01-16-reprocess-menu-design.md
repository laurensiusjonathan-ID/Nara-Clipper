# Reprocess Menu Design

## Overview
Add Reprocess menu to home page header and show job list on reprocess page.

## UI Changes

### Home (index.html)
- Add "Reprocess" link next to Settings in header

### Reprocess Page
- Replace manual Job ID input with auto-loaded job list
- Simple table: Job ID (truncated) + created date
- Click row = load job details
- Sort by date descending

## Backend Changes

### New endpoint: GET /api/jobs
- Scan TEMP_DIR for job folders
- Read metadata.json from each
- Return: [{job_id, created_at}, ...]
- Sort by created_at descending

### New route: GET /reprocess
- Serve reprocess.html template

## File Changes
1. main.py - add /reprocess route and /api/jobs endpoint
2. templates/index.html - add Reprocess link in header
3. templates/reprocess.html - replace input with job list

## Not Included
- Pagination
- Search/filter
- Delete job functionality
