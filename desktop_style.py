STYLES = """
QWidget { color: #202c37; font-family: 'Microsoft YaHei UI', 'Segoe UI'; font-size: 13px; }
QMainWindow, QDialog, QWidget#workspace { background: #f2f5f9; }
QFrame#rail { background: #fbfcfe; border: 1px solid #e0e7ee; border-radius: 14px; }
QFrame#card, QFrame#transport { background: #ffffff; border: 1px solid #dfe7ef; border-radius: 14px; }
QFrame#summary { background: #edf7f6; border: 1px solid #daecea; border-radius: 12px; }
QLabel#brand { font-size: 20px; font-weight: 700; }
QLabel#title { font-size: 27px; font-weight: 700; }
QLabel#heading { font-size: 16px; font-weight: 700; }
QLabel#label { font-size: 12px; font-weight: 600; color: #536577; }
QLabel#muted { color: #5c6e81; font-size: 12px; }
QLabel#active { padding: 4px 9px; border-radius: 7px; background: #e2f2ed; color: #087359; }
QPushButton { background: #ffffff; border: 1px solid #d7e1ea; padding: 8px 13px; border-radius: 8px; min-height: 18px; }
QPushButton:hover { background: #edf5f7; border-color: #beced9; }
QPushButton:focus, QLineEdit:focus { border: 1px solid #108377; }
QPushButton:disabled { color: #718096; border-color: #e4eaf0; background: #f6f8fa; }
QPushButton#primary { color: #ffffff; background: #087a6e; border-color: #087a6e; font-weight: 600; }
QPushButton#primary:hover { background: #08695f; border-color: #08695f; }
QPushButton#primary:disabled { color: #536b74; background: #e3eeed; border-color: #e3eeed; }
QPushButton#nav { text-align: left; padding-left: 12px; border: 1px solid transparent; border-left: 3px solid transparent; background: transparent; }
QPushButton#nav:hover { background: #eff4f8; }
QPushButton#nav:checked { background: #e8f4f2; border-left: 3px solid #087a6e; color: #075f57; font-weight: 700; }
QListWidget { background: transparent; border: none; padding-top: 3px; outline: none; }
QListWidget::item { padding: 8px 9px; border-radius: 6px; }
QListWidget::item:hover { background: #eff4f8; }
QListWidget::item:selected { background: #e8f4f2; color: #075f57; }
QLineEdit { background: #ffffff; border: 1px solid #d7e1ea; padding: 9px 12px; border-radius: 8px; selection-background-color: #087a6e; }
QTableWidget { border: 1px solid #e4ebf1; border-radius: 9px; background: #ffffff; alternate-background-color: #f7fafd; outline: none; }
QTableWidget::item { padding: 0 10px; border: none; }
QTableWidget::item:selected { background: #e1f0ed; color: #185d55; }
QHeaderView { background: #f2f6fa; }
QHeaderView::section { background: #f2f6fa; color: #536577; border: none; padding: 8px 10px; font-weight: 600; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: #e1e8ee; }
QSlider::sub-page:horizontal { border-radius: 2px; background: #087a6e; }
QSlider::handle:horizontal { background: #087a6e; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }
QSlider::handle:disabled { background: #aab7c3; }
QCheckBox { spacing: 7px; }
"""
