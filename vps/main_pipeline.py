"""Nara VPS pipeline — torch-free Flask API (contract-identical with root main.py)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

# fail-fast: config must load (and resolve to the vps/ copy) at import time
import config
from flask import Flask, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

@app.route('/api/health')
def health():
    return jsonify({'app_mode': 'vps', 'torch_free': True, 'version': '1.0.0'})
