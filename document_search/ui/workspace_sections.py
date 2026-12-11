"""Disclosure sections share the application layout vocabulary."""
from .theme import Section


class WorkspaceSection(Section):
    def __init__(self,title,parent=None,*,expanded=False):
        super().__init__(title,parent=parent,collapsible=True,expanded=expanded)
