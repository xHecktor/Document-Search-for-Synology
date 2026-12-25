"""Storage inspection layered on the shared, read-only surface steps."""
from PySide6.QtWidgets import QDialogButtonBox,QSplitter,QStyleOptionViewItem
from .testlauf_report import report_names
from .testlauf_surface import SurfaceSteps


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
        columns.append(dict(name=tree.headerItem().text(column),breite=available,
                            benoetigt=needed,vollstaendig_lesbar=complete))
    return dict(spalten=columns,waagerechte_bildlaufleiste=tree.horizontalScrollBar().isVisible(),
                bildlauf_maximum=tree.horizontalScrollBar().maximum(),kopfbreite=header.length(),
                sichtbare_baumbreite=tree.viewport().width(),baumbreite=tree.width())


class StorageSurfaceSteps(SurfaceSteps):
    def surface_step(self,step):
        super().surface_step(step)
        area=step['bereich']
        if area not in ('speicherort','netzwerkfreigaben'):return
        from .ui.mapping_dialog import MappingDialog
        from .ui.network_shares_dialog import NetworkSharesDialog
        expected=MappingDialog if area=='speicherort' else NetworkSharesDialog
        dialog=next(widget for widget in self.surface_dialogs if isinstance(widget,expected))
        condition,deadline=self.waiting;state={}
        def ready():
            if dialog.__dict__.get('_build_complete') is False:return False
            if state.get('cancelled') is not None:
                if any(task.identifier in self.window.jobs for task in state['cancelled']):return False
                self.extra['abbruch_ohne_fehler']=not any(r['event'] in ('failure','ui_exception') for r in self.diagnostic_events[self.diagnostic_cursor:])
                if not self.extra['abbruch_ohne_fehler']:raise AssertionError('Closing the dialog was logged as an error.')
                return True
            if step.get('zugriffsart')=='netzwerkfreigabe' and not state.get('network'):
                pending=self.window.jobs.get(dialog.connection_identifier)
                if pending is not None and (not step.get('abbruch') or pending.kind=='mapping_connections'):return False
                dialog.kind.setCurrentIndex(dialog.kind.findData('SMB'));state['network']=True
                # The field stays empty if the name belongs to another account; then the offered path (derived_path)
                # counts.
                offered=getattr(getattr(dialog,'derived_path',None),'full_path','') or ''
                self.extra['windows_pfad_angeboten']=bool(not dialog.root.text() and offered)
                if not (dialog.root.text() or offered):raise AssertionError('A Windows network path is missing for this NAS folder.')
            if step.get('abbruch'):
                if area=='speicherort':
                    dialog.check_timer.stop();dialog.check()
                    identifiers=(dialog.identifier,dialog.connection_identifier)
                else:
                    pending=self.window.jobs.get(dialog.pending)
                    if pending is not None and pending.kind=='windows_shares_fast':return False
                    if pending is None:dialog.refresh_details(dialog.prefix(),dialog.address.currentText().strip())
                    identifiers=(dialog.pending,dialog.access_pending)
                tasks=[self.window.jobs[i] for i in identifiers if i in self.window.jobs]
                if not tasks:raise AssertionError('There is no pending check to cancel.')
                self.extra['abgebrochene_pruefungen']=[task.kind for task in tasks]
                settings=dialog.settings;dialog.reject();settings.reject()
                self.window.finish_settings(settings,settings.result())
                self.surface_dialogs.discard(dialog);self.surface_dialogs.discard(settings)
                if not all(task.cancelled.is_set() for task in tasks):raise AssertionError('Closing the dialog did not cancel the checks.')
                state['cancelled']=tasks
                return False
            if area=='speicherort' and (dialog.check_timer.isActive() or dialog.identifier is not None):return False
            if area=='speicherort' and state.get('clicks',0)<step.get('ordnerklicks',0):
                items=list(dialog.tree.items())
                if len(items)<2:raise AssertionError('At least two readable NAS folders are needed for folder clicks.')
                current=dialog.tree.currentItem()
                item=next(item for item in items if item is not current)
                dialog.tree.setCurrentItem(item)
                state['clicks']=state.get('clicks',0)+1
                self.extra['ordnerklicks']=state['clicks']
                return False
            if not state.get('split'):
                split=dialog.findChild(QSplitter);sizes=split.sizes()
                state['before']=dialog.tree.width()
                split.setSizes([sizes[0]+80,max(1,sizes[1]-80)]);state['split']=True
                return False
            geometry=(dialog.tree.width(),tuple(dialog.tree.columnWidth(i) for i in range(2)))
            if state.get('geometry')!=geometry:state['geometry']=geometry;return False
            if area=='speicherort':
                measurement=dialog._open_measurement
                sizes=[measurement.initial_size]+[(row['width'],row['height']) for row in measurement.sizes]
                self.extra.update(groessenwechsel=[report_names(size) for size in measurement.sizes],
                    breitenwechsel=sum(a[0]!=b[0] for a,b in zip(sizes,sizes[1:])),
                    hoehenwechsel=sum(a[1]!=b[1] for a,b in zip(sizes,sizes[1:])))
                if self.extra['breitenwechsel'] or self.extra['hoehenwechsel']>1:raise AssertionError('Storage location: the window size changes after it is shown.')
            self.extra['baum_vor_trennleiste']=state['before']
            self.extra['baum_waechst_mit']=dialog.tree.width()>state['before']
            return condition()
        self.waiting=(ready,deadline)

    def surface_picture(self,widget,area,suffix=''):
        if area in ('speicherort','netzwerkfreigaben'):
            self.extra.update(tree_geometry(widget.tree))
            enough=sum(c['benoetigt'] for c in self.extra['spalten'])<=widget.tree.viewport().width()
            if enough and (self.extra['waagerechte_bildlaufleiste'] or not all(c['vollstaendig_lesbar'] for c in self.extra['spalten'])):
                raise AssertionError('The tree columns do not use the available space completely.')
            if area=='speicherort':
                self.extra.update(erreichbar=widget.checked,
                    uebernehmen_aktiv=widget.buttons.button(QDialogButtonBox.StandardButton.Apply).isEnabled())
                if widget.kind.currentData()=='SMB' and widget.root.text() and not widget.checked:
                    raise AssertionError('The network path is not reachable; Apply stays locked.')
        return super().surface_picture(widget,area,suffix)
