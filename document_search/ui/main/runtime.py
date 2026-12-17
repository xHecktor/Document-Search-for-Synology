"""Mutable application dependencies shared as data, never a window facade."""
from dataclasses import dataclass, field, replace
from typing import Any

from ...auth.states import state_code


@dataclass
class Runtime:
    config: Any
    settings_store: Any
    service: Any
    service_factory: Any
    demo: bool = False
    office_warm_requested: bool = False

    related: Any = None
    dictionary: Any = None

    account_services: dict = field(default_factory=dict, init=False, repr=False)
    search_account_ids: tuple[str, ...] = ()
    search_all_accounts: bool = False
    account_search: Any = field(default=None, init=False, repr=False)

    def __post_init__(self):
        self.bind_photos_cache(self.service)

    def bind_photos_cache(self, service):
        from ...photos.api import PhotoFolders

        folders = getattr(service, '_photo_folders', None)
        if isinstance(folders, PhotoFolders) and service.config.account_id:
            folders.bind(self.settings_store.account_data(service.config) / 'photos.sqlite3')

    def prepare_account_search(self, *, photos=False):
        from ...search.account_search import AccountSearch

        self.account_search = None
        self.search_account_ids = ()
        accounts = tuple(item for item in self.config.with_account_settings().accounts if not item.account_disabled)
        if self.demo or not accounts or (not photos and (not self.search_all_accounts or len(accounts) < 2)):
            return
        accounts = sorted(accounts, key=lambda item: item.id != self.config.account_id)
        if not self.search_all_accounts:
            accounts = accounts[:1]
        self.search_account_ids = tuple(item.id for item in accounts)
        self.account_search = AccountSearch((item, self.service_for_account(item.id)) for item in accounts)

    def photos_accounts(self):
        if self.demo:
            return ()
        config = self.config.with_account_settings()
        accounts = (item for item in config.accounts
                    if (self.search_all_accounts or item.id == config.account_id)
                    and not item.account_disabled and (item.photos_personal or item.photos_shared))
        return tuple((item, self.service_for_account(item.id)) for item in accounts)

    @property
    def search_service(self):
        return self.account_search or self.service

    def service_for_account(self, identifier):
        if identifier == self.config.account_id:
            self.bind_photos_cache(self.service)
            return self.service
        config = self.config.for_account(identifier)
        service = self.account_services.get(identifier)
        if service is None or replace(service.config, account_storage_id=service.config.account_id) != config:
            service = self.service_factory(config)
            self.bind_photos_cache(service)
            self.account_services[identifier] = service
        return service

    def service_for_hit(self, hit):
        return self.service_for_account(hit.account_id) if hit.account_id else self.service

    def keepalive_peers(self):
        for account in self.config.with_account_settings().accounts:
            if account.id == self.config.account_id or account.account_disabled:
                continue
            service = self.account_services.get(account.id)
            if service is not None and state_code(getattr(service.sessions(), 'state', '')) == 'connected':
                yield service

    def expansion_planner(self, *, selections=None):
        from ...search.expansion import SearchExpansionPlanner
        return SearchExpansionPlanner(self.config.synonym_groups, disabled=self.config.disabled_synonym_groups,
                                      store=self.related, dictionary=self.dictionary,
                                      remember_choices=self.config.remember_related_choices, selections=selections, all_suggestions=True)
