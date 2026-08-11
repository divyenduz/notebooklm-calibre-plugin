from calibre.customize import InterfaceActionBase

class NotebookLMPlugin(InterfaceActionBase):
    name = 'notebooklm_plugin'
    description = 'Generates an Audio Overview in NotebookLM for the selected book.'
    supported_platforms = ['windows', 'osx', 'linux']
    author = 'Antigravity'
    version = (1, 0, 0)
    minimum_calibre_version = (5, 0, 0)
    
    actual_plugin = 'calibre_plugins.notebooklm_plugin.ui:NotebookLMAction'
