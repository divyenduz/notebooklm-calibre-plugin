import os
import json
import time
import tempfile
import subprocess
import threading
from qt.core import QDialog, QVBoxLayout, QLabel, QProgressBar, pyqtSignal, QPushButton, QIcon

from calibre.gui2.actions import InterfaceAction
from calibre.gui2 import error_dialog

class ProgressDialog(QDialog):
    update_status_signal = pyqtSignal(str)
    update_progress_signal = pyqtSignal(int)
    finished_signal = pyqtSignal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Generating NotebookLM Audio')
        self.setFixedSize(450, 150)
        self.layout = QVBoxLayout(self)
        
        self.status_label = QLabel('Starting...', self)
        self.status_label.setWordWrap(True)
        self.layout.addWidget(self.status_label)
        
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.layout.addWidget(self.progress_bar)

        self.close_btn = QPushButton('Close')
        self.close_btn.clicked.connect(self.accept)
        self.close_btn.setEnabled(False)
        self.layout.addWidget(self.close_btn)

        self.update_status_signal.connect(self.set_status)
        self.update_progress_signal.connect(self.set_progress)
        self.finished_signal.connect(self.on_finished)

    def set_status(self, text):
        self.status_label.setText(text)
        
    def set_progress(self, val):
        if val == 0:
            self.progress_bar.setRange(0, 0) # Indeterminate
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(val)

    def on_finished(self, msg, success):
        self.status_label.setText(msg)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if success else 0)
        self.close_btn.setEnabled(True)
        if not success:
            self.status_label.setStyleSheet("color: red;")


class NotebookLMAction(InterfaceAction):
    name = 'notebooklm_plugin'
    action_spec = ('NotebookLM Audio', None, 'Generate NotebookLM Audio Overview', 'Ctrl+Alt+N')

    def genesis(self):
        self.qaction.setIcon(QIcon(I('ai.png')))
        self.qaction.triggered.connect(self.generate_audio)

    def generate_audio(self):
        book_ids = self.gui.library_view.get_selected_ids()
        if not book_ids:
            error_dialog(self.gui, 'No book selected', 'Please select at least one book in your library first.', show=True)
            return

        db = self.gui.current_db.new_api
        books_to_process = []
        
        for book_id in book_ids:
            title = db.field_for('title', book_id)
            formats = db.formats(book_id, verify_formats=True)
            if not formats:
                continue

            # Prefer PDF/TXT as they work best with NotebookLM. 
            # Fallback to other common formats that nlm/Drive might support.
            format_to_use = None
            for fmt in ('PDF', 'TXT', 'EPUB', 'MOBI', 'AZW3'):
                if fmt in formats:
                    format_to_use = fmt
                    break
            
            if format_to_use:
                file_path = db.format_abspath(book_id, format_to_use)
                books_to_process.append((title, file_path, book_id))

        if not books_to_process:
            error_dialog(self.gui, 'Unsupported formats', 'None of the selected books have a valid format.', show=True)
            return

        self.progress_dialog = ProgressDialog(self.gui)
        
        # Start background task
        thread = threading.Thread(target=self.run_nlm_pipeline, args=(books_to_process, self.progress_dialog))
        thread.daemon = True
        thread.start()

        # Show dialog modal
        self.progress_dialog.exec_()

    def _run_cmd(self, cmd):
        import shutil
        nlm_path = shutil.which('nlm')
        if not nlm_path:
            nix_path = os.path.expanduser('~/.nix-profile/bin/nlm')
            nlm_path = nix_path if os.path.exists(nix_path) else os.path.expanduser('~/.local/bin/nlm')
        
        if cmd[0] == 'nlm':
            cmd[0] = nlm_path

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise Exception(f"Command failed: {' '.join(cmd)}\nError: {result.stderr}")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            return result.stdout

    def run_nlm_pipeline(self, books, dialog):
        try:
            total_books = len(books)
            for i, (title, file_path, book_id) in enumerate(books):
                prefix = f"[{i+1}/{total_books}] " if total_books > 1 else ""
                
                # 1. Create Notebook
                dialog.update_status_signal.emit(f'{prefix}Creating notebook for "{title}"...')
                nb_res = self._run_cmd(['nlm', 'notebook', 'create', f'Audio: {title}', '--json'])
                
                notebook_id = None
                if isinstance(nb_res, dict) and 'notebook_id' in nb_res:
                    notebook_id = nb_res['notebook_id']
                elif isinstance(nb_res, dict) and 'id' in nb_res:
                    notebook_id = nb_res['id']
                elif isinstance(nb_res, list) and len(nb_res) > 0:
                    notebook_id = nb_res[0].get('notebook_id') or nb_res[0].get('id')
                    
                if not notebook_id:
                    raise Exception(f"Failed to get notebook ID from response: {nb_res}")

                # 2. Add Source
                dialog.update_status_signal.emit(f'{prefix}Uploading book file ({os.path.basename(file_path)})... (this may take a bit)')
                self._run_cmd(['nlm', 'source', 'add', notebook_id, '--file', file_path, '--wait', '--json'])
                
                # 3. Create Audio
                dialog.update_status_signal.emit(f'{prefix}Triggering Audio Overview generation...')
                self._run_cmd(['nlm', 'audio', 'create', notebook_id, '--confirm', '--json'])
                
                progress = int(((i + 1) / total_books) * 100)
                dialog.update_progress_signal.emit(progress)
                
            # We don't wait for generation or download it automatically anymore, as requested.
            dialog.finished_signal.emit('Success! Your audio will be generated shortly on NotebookLM.', True)

        except Exception as e:
            dialog.finished_signal.emit(f'Error: {str(e)}', False)
