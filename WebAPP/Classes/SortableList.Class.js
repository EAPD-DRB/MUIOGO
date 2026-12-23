// Small dependency-free replacement for the connected jqxSortable lists used by Config.
export class SortableList {
    static connect(selectors) {
        const containers = selectors.map(selector => document.querySelector(selector)).filter(Boolean);
        const group = new Set(containers);
        containers.forEach(container => {
            if (container._sortableAbort) container._sortableAbort.abort();
            const abort = new AbortController();
            container._sortableAbort = abort;
            const signal = abort.signal;
            container.querySelectorAll('.sortable-item').forEach(item => {
                item.draggable = true;
                item.tabIndex = 0;
                item.setAttribute('role', 'listitem');
            });
            container.setAttribute('role', 'list');
            container.addEventListener('dragstart', event => {
                const item = event.target.closest('.sortable-item');
                if (!item) return;
                SortableList.dragged = item;
                item.classList.add('osy-sortable-dragging');
                event.dataTransfer.effectAllowed = 'move';
                event.dataTransfer.setData('text/plain', item.id);
            }, { signal });
            container.addEventListener('dragover', event => {
                if (!SortableList.dragged || !group.has(SortableList.dragged.parentElement)) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = 'move';
            }, { signal });
            container.addEventListener('drop', event => {
                const item = SortableList.dragged;
                if (!item || !group.has(item.parentElement)) return;
                event.preventDefault();
                const target = event.target.closest('.sortable-item');
                if (target && target.parentElement === container && target !== item) container.insertBefore(item, target);
                else container.appendChild(item);
                item.classList.remove('osy-sortable-dragging');
                SortableList.dragged = null;
                container.dispatchEvent(new CustomEvent('sortchange', { bubbles: true }));
            }, { signal });
            container.addEventListener('dragend', () => {
                if (SortableList.dragged) SortableList.dragged.classList.remove('osy-sortable-dragging');
                SortableList.dragged = null;
            }, { signal });
        });
    }

    static ids(selector) {
        const container = document.querySelector(selector);
        return container ? [...container.querySelectorAll(':scope > .sortable-item')].map(item => item.id) : [];
    }
}
