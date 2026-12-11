import unittest
from unittest.mock import Mock, patch
from document_search.drive.explorer import reveal_files, select_in_folder
from document_search.drive.paths import PathMapping, PathResolver
from document_search.search.models import SearchHit
from document_search.search.service import DocumentService
from document_search.config.settings import Config
from document_search.preview.batch import prepare, execute
import threading


class ExplorerSelectionTests(unittest.TestCase):
    def test_single_file_uses_select_argument_without_shell(self):
        path=r'C:\Drive\Beispiel ä & #.pdf'
        with patch('document_search.drive.explorer.os.name','nt'),patch('document_search.drive.explorer.select_in_folder') as selected,patch('document_search.drive.explorer.subprocess.Popen') as opened:
            reveal_files((path,))
        selected.assert_called_once_with((path,))
        opened.assert_not_called()

    def test_multiple_in_one_folder_use_one_shell_selection(self):
        paths=(r'C:\Drive\A.pdf',r'C:\Drive\B.pdf')
        with patch('document_search.drive.explorer.os.name','nt'), patch('document_search.drive.explorer.select_in_folder') as selected, patch('document_search.drive.explorer.subprocess.Popen') as opened:
            reveal_files(paths)
        selected.assert_called_once_with(paths)
        opened.assert_not_called()

    def test_native_shell_selection_releases_every_pidl(self):
        import ctypes
        shell,ole=Mock(),Mock()
        pointers=iter((100,200,300))
        def parse(path,unused,out,*args):
            out._obj.value=next(pointers)
            return 0
        shell.SHParseDisplayName.side_effect=parse
        shell.ILFindLastID.side_effect=lambda pointer:pointer.value+1
        shell.SHOpenFolderAndSelectItems.return_value=0
        ole.CoInitializeEx.return_value=0
        with patch.object(ctypes,'WinDLL',create=True,side_effect=(shell,ole)):
            select_in_folder((r'C:\Drive\A.pdf',r'C:\Drive\B.pdf'))
        args=shell.SHOpenFolderAndSelectItems.call_args.args
        self.assertEqual(args[0].value,100)
        self.assertEqual(args[1],2)
        self.assertEqual(list(args[2]),[201,301])
        self.assertEqual(ole.CoTaskMemFree.call_count,3)
        ole.CoUninitialize.assert_called_once()

    def test_batch_retains_all_file_identities_until_one_reveal(self):
        selected=Mock()
        resolver=PathResolver([PathMapping('/home/Drive',r'C:\Drive')], exists=lambda p:True,canonicalize=lambda p:p)
        service=DocumentService(Config(),resolver=resolver,reveal_files=selected)
        hits=tuple(SearchHit(n,'/home/Drive/'+n,'/volume/home/Drive/'+n,False) for n in ('A.pdf','B.pdf'))
        try:
            plan=prepare(service,hits,'folder',threading.Event())
            self.assertEqual(len(plan.items),1)
            execute(service,plan.items[0],'folder',threading.Event())
            selected.assert_called_once_with((r'C:\Drive\A.pdf',r'C:\Drive\B.pdf'))
        finally:
            service.close()
