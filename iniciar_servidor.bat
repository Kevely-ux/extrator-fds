@echo off
cd /d "C:\Users\nayar\OneDrive\Desktop\extrator-fds"
"C:\Users\nayar\AppData\Local\Python\pythoncore-3.14-64\Scripts\streamlit.exe" run streamlit_app.py --server.port 8501 --server.address 0.0.0.0 --server.headless true
