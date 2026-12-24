"""Parallel search with a separate paging cursor for each participating account."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field, replace
from math import ceil
import posixpath
import re
import unicodedata
from urllib.parse import urlsplit

from ..config.accounts import account_abbreviation
from ..diagnostics import ACCOUNT
from ..errors import SearchError, UserCancelled
from .counts import CATEGORIES, NativeCounts
from .models import SearchPage
from PySide6.QtCore import QObject


class AccountSearchTexts(QObject):
    pass



def merge_path(hit):
    if hit.source == 'drive':
        if hit.drive_owner and hit.drive_path:
            return unicodedata.normalize('NFC', posixpath.normpath('/homes/' + hit.drive_owner + hit.drive_path))
        return hit.doc_id or 'drive:' + hit.share_path
    path = hit.absolute_nas_path
    parts = path.split('/', 2)
    if (len(parts) == 3 and re.fullmatch(r'volume[0-9]+', parts[1])
            and re.match(r'(?:homes/[^/]+/(?:Drive|Photos)|photo)/', parts[2])):
        return '/' + parts[2]
    return path


def account_row(hit, account, path):
    endpoint = urlsplit(account.dsm_url)
    nas = (endpoint.hostname or '').casefold()
    return replace(hit, account_id=account.id, account_username=account.username,
                   merged_identity=nas + '\0' + merge_path(hit),
                   visible_accounts=((account.id, account.name, account.color),),
                   universal_accounts=(account.id,) if hit.source == 'universal' else ()), path


def parallel(accounts, cancelled, operation):
    if not accounts:
        return []
    results = []

    def run(account, service):
        token = ACCOUNT.set(account_abbreviation(account.id))
        try:
            return operation(account, service)
        finally:
            ACCOUNT.reset(token)

    with ThreadPoolExecutor(max_workers=min(4, len(accounts))) as pool:
        tasks = [(account, pool.submit(copy_context().run, run, account, service)) for account, service in accounts]
        for account, future in tasks:
            if cancelled.is_set():
                raise UserCancelled()
            try:
                results.append((account, future.result()))
            except UserCancelled:
                raise
            except SearchError as error:
                results.append((account, error))
    return results


@dataclass
class PageCursor:
    positions: dict = field(default_factory=dict)
    finished: set = field(default_factory=set)
    totals: dict = field(default_factory=dict)
    signatures: dict = field(default_factory=dict)
    results_by_offset: dict = field(default_factory=dict)
    failed: dict = field(default_factory=dict)


class AccountSearch:
    def __init__(self, accounts):
        self.accounts = tuple(accounts)
        self.cursors = {}

    def search(self, keyword, mode, offset, cancelled, *, size, filters, query_id, query_serial):
        from .service import SearchResults

        cursor = self.cursors.setdefault(query_id, PageCursor())
        if offset in cursor.results_by_offset:
            return cursor.results_by_offset[offset]
        pending = tuple((account, service) for account, service in self.accounts if account.id not in cursor.finished)
        hits, paths = [], []
        if pending:
            batch = min(100, max(1, ceil(size / len(pending))))

            def search_one(account, service):
                return service.search(keyword, mode, cursor.positions.get(account.id, 0), cancelled,
                                      size=batch, filters=filters, query_id=query_id, query_serial=query_serial)

            for account, result in parallel(pending, cancelled, search_one):
                if isinstance(result, SearchError):
                    cursor.failed[account.id] = account.name
                    cursor.finished.add(account.id)
                    continue
                page = result.page
                cursor.totals[account.id] = page.total
                signature = tuple((hit.absolute_nas_path, hit.doc_id) for hit in page.hits)
                if signature and signature == cursor.signatures.get(account.id):
                    cursor.failed[account.id] = account.name
                    cursor.finished.add(account.id)
                    continue
                cursor.signatures[account.id] = signature
                if page.server_has_error or page.unavailable_count:
                    cursor.failed[account.id] = account.name
                if not page.hits or page.next_offset is None:
                    cursor.finished.add(account.id)
                    cursor.totals[account.id] = cursor.positions.get(account.id, 0)
                else:
                    cursor.positions[account.id] = page.next_offset
                for hit, path in zip(page.hits, result.paths):
                    scoped, path = account_row(hit, account, path)
                    hits.append(scoped)
                    paths.append(path)
        if len(cursor.failed) == len(self.accounts) and not hits and not offset:
            raise SearchError(lambda: AccountSearchTexts.tr("Search failed for all accounts involved. Check the sign-in in the account list."))
        total = max(offset + len(hits), sum(cursor.totals.values())) if pending else offset
        result = SearchResults(SearchPage(tuple(hits), total, offset, size), tuple(paths), keyword, mode,
                               tuple(cursor.failed.values()))
        # Only the last response may be needed for an idempotent repeated request.
        cursor.results_by_offset = {offset: result}
        return result

    def indicate(self, query, cancelled):
        counts = [result for _, result in parallel(self.accounts, cancelled,
                  lambda _account, service: service.indicate(query, cancelled))
                  if not isinstance(result, SearchError)]
        if len(counts) != len(self.accounts):
            raise SearchError(lambda: AccountSearchTexts.tr("A confirmed result count is missing for at least one account."))
        return NativeCounts(**{name: sum(getattr(result, name) for result in counts) for name in CATEGORIES})

    def drive_search(self, query, cancelled, directory, stop=None):
        from ..drive.api import DriveResult

        rows = []
        failures = []
        available = False
        complete = True
        kinds = []
        for account, result in parallel(self.accounts, cancelled, lambda _account, service: (
                service, service.drive_search(query, cancelled, directory=directory, stop=stop))):
            if isinstance(result, SearchError):
                complete = False
                failures.append(account.name)
                continue
            service, (found, response, _warnings) = result
            available |= found
            complete &= response.complete
            if not response.complete:
                failures.append(account.name)
                kinds.append(response.kind)
            rows.extend(account_row(hit, account, path) for hit, path in service.drive_rows(response.hits))
        proven_paths = {(hit.merged_identity.split('\0', 1)[0], hit.doc_id): hit.merged_identity
                        for hit, _ in rows if hit.doc_id and hit.drive_owner and hit.drive_path}
        rows = [(replace(hit, merged_identity=proven_paths.get(
                    (hit.merged_identity.split('\0', 1)[0], hit.doc_id), hit.merged_identity)), path)
                for hit, path in rows]
        from ..drive.api import memory_reason

        memory = 'memory' in kinds
        return available, DriveResult(tuple(hit for hit, _ in rows), complete,
                                      memory_reason() if memory else ', '.join(failures),
                                      kind='memory' if memory else next((kind for kind in kinds if kind), '')), (), tuple(rows)
