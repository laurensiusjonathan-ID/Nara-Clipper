"""Nara Clipper VPS entrypoint — run: python app_vps.py"""
import os
os.environ['NARA_MODE'] = 'vps'
from main_pipeline import app
import config
if __name__ == '__main__':
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG)
