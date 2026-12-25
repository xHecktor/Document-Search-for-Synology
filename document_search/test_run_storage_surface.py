"""Storage inspection layered on the shared, read-only surface steps."""
from PySide6.QtWidgets import QDialogButtonBox,QSplitter,QStyleOptionViewItem
from .test_run_surface import SurfaceSteps


def tree_geometry(tree):
    columns=[];header=tree.header()
    for column in range(tree.columnCount()):
        needed=header.sectionSizeHint(column);available=tree.columnWidth(column)
        complete=available>=needed
        for item in tree.items():
            index=tree.indexFromItem(item,column);rect=tree.visualRect(index)
            if not rect.isValid():continue
            option=QStyleOptionViewItem();option.initFrom(tree)
            delegate=tree.itemDelegateForColumn(column) or tree.itemDelegate()
            width=delegate.sizeHint(option,index).width()
            needed=max(needed,width+available-rect.width())
            complete=complete and rect.width()>=width
        columns.append(dict(name=tree.headerItem().text(column),width=available,
                            needed=needed,fully_readable=complete))
    return dict(columns=columns,horizontal_scroll_bar=tree.horizontalScrollBar().isVisible(),
                scrolling_maximum=tree.horizontalScrollBar().maximum(),header_width=header.length(),
                visible_tree_width=tree.viewport().width(),tree_width=tree.width())


class StorageSurfaceSteps(SurfaceSteps):
    def surface_step(self,step):
        super().surface_step(step)
        area=step['area']
        if area not in ('storage_location','network_shares'):return
        from .ui.mapping_dialog import MappingDialog
        from .ui.network_shares_dialog import NetworkSharesDialog
        expected=MappingDialog if area=='storage_location' else NetworkSharesDialog
        dialog=next(widget for widget in self.surface_dialogs if isinstance(widget,expected))
        condition,deadline=self.waiting;state={}
        def ready():
            if dialog.__dict__.get('_build_complete') is False:return False
            if state.get('cancelled') is not None:
                if any(task.identifier in self.window.jobs for task in state['cancelled']):return False
                self.extra['cancellation_without_error']=not any(r['event'] in ('failure','ui_exception') for r in self.diagnostic_events[self.diagnostic_cursor:])
                if not self.extra['cancellation_without_error']:raise AssertionError('Closing the dialog was logged as an error.')
                return True
            if step.get('access_kind')=='network_share' and not state.get('network'):
                pending=self.window.jobs.get(dialog.connection_identifier)
                if pending is not None and (not step.get('cancellation') or pending.kind=='mapping_connections'):return False
                dialog.kind.setCurrentIndex(dialog.kind.findData('SMB'));state['network']=True
                # The field stays empty if the name belongs to another account; then the offered path (derived_path)
                # counts.
                offered=getattr(getattr(dialog,'derived_path',None),'full_path','') or ''
                self.extra['windows_path_offered']=bool(not dialog.root.text() and offered)
                if not (dialog.root.text() or offered):raise AssertionError('A Windows network path is missing for this NAS folder.')
            if step.get('cancellation'):
                if area=='storage_location':
                    dialog.check_timer.stop();dialog.check()
                    identifiers=(dialog.identifier,dialog.connection_identifier)
                else:
                    pending=self.window.jobs.get(dialog.pending)
                    if pending is not None and pending.kind=='windows_shares_fast':return False
                    if pending is None:dialog.refresh_details(dialog.prefix(),dialog.address.currentText().strip())
                    identifiers=(dialog.pending,dialog.access_pending)
                tasks=[self.window.jobs[i] for i in identifiers if i in self.window.jobs]
                if not tasks:raise AssertionError('There is no pending check to cancel.')
                self.extra['canceled_checks']=[task.kind for task in tasks]
                settings=dialog.settings;dialog.reject();settings.reject()
                self.window.finish_settings(settings,settings.result())
                self.surface_dialogs.discard(dialog);self.surface_dialogs.discard(settings)
                if not all(task.cancelled.is_set() for task in tasks):raise AssertionError('Closing the dialog did not cancel the checks.')
                state['cancelled']=tasks
                return False
            if area=='storage_location' and (dialog.check_timer.isActive() or dialog.identifier is not None):return False
            if area=='storage_location' and state.get('clicks',0)<step.get('folder_clicks',0):
                items=list(dialog.tree.items())
                if len(items)<2:raise AssertionError('At least two readable NAS folders are needed for folder clicks.')
                current=dialog.tree.currentItem()
                item=next(item for item in items if item is not current)
                dialog.tree.setCurrentItem(item)
                state['clicks']=state.get('clicks',0)+1
                self.extra['folder_clicks']=state['clicks']
                return False
            if not state.get('split'):
                split=dialog.findChild(QSplitter);sizes=split.sizes()
                state['before']=dialog.tree.width()
                split.setSizes([sizes[0]+80,max(1,sizes[1]-80)]);state['split']=True
                return False
            geometry=(dialog.tree.width(),tuple(dialog.tree.columnWidth(i) for i in range(2)))
            if state.get('geometry')!=geometry:state['geometry']=geometry;return False
            if area=='storage_location':
                measurement=dialog._open_measurement
                sizes=[measurement.initial_size]+[(row['width'],row['height']) for row in measurement.sizes]
                self.extra.update(size_change=[size for size in measurement.sizes],
                    width_change=sum(a[0]!=b[0] for a,b in zip(sizes,sizes[1:])),
                    height_change=sum(a[1]!=b[1] for a,b in zip(sizes,sizes[1:])))
                if self.extra['width_change'] or self.extra['height_change']>1:raise AssertionError('Storage location: the window size changes after it is shown.')
            self.extra['tree_before_divider']=state['before']
            self.extra['tree_grows_with']=dialog.tree.width()>state['before']
            return condition()
        self.waiting=(ready,deadline)

    def surface_picture(self,widget,area,suffix=''):
        if area in ('storage_location','network_shares'):
            self.extra.update(tree_geometry(widget.tree))
            enough=sum(c['needed'] for c in self.extra['columns'])<=widget.tree.viewport().width()
            if enough and (self.extra['horizontal_scroll_bar'] or not all(c['fully_readable'] for c in self.extra['columns'])):
                raise AssertionError('The tree columns do not use the available space completely.')
            if area=='storage_location':
                self.extra.update(reachable=widget.checked,
                    take_over_active=widget.buttons.button(QDialogButtonBox.StandardButton.Apply).isEnabled())
                if widget.kind.currentData()=='SMB' and widget.root.text() and not widget.checked:
                    raise AssertionError('The network path is not reachable; Apply stays locked.')
        return super().surface_picture(widget,area,suffix)
