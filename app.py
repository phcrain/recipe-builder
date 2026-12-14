"""
Recipe Doc Builder - Shiny for Python app.

Runs entirely in the browser when exported with shinylive, or locally with `shiny run app.py`
"""
from shiny import App
from src.ui import app_ui
from src.server import app_server

app = App(app_ui, app_server)
