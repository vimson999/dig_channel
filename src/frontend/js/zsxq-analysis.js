(() => {
    const SUPPORTED_KINDS = ['pdf', 'audio', 'audio-pdf'];
    const KIND_META = {
        pdf: {
            label: 'PDF 资料',
            shortLabel: 'PDF',
            uploadHint: '支持 zsxq-list-export/v1。当前只分析 PDF 清单元数据，不读取 PDF 正文。',
            countLabel: 'PDF 数量',
        },
        audio: {
            label: '音频资料',
            shortLabel: '音频',
            uploadHint: '支持 zsxq-list-export/v1。当前只分析音频清单元数据，不读取音频转写。',
            countLabel: '音频数量',
        },
        'audio-pdf': {
            label: '音频PDF热度',
            shortLabel: '音频PDF热度',
            uploadHint: '支持 zsxq-list-export/v1（可通过插件「音频PDF热度」直接推送，或手动上传 JSON）。',
            countLabel: '调研纪要 PDF',
        },
    };

    const state = {
        kind: 'pdf',
        selectedFile: null,
        historyPage: 1,
        historyPerPage: 20,
        historyPagination: null,
        itemsPage: 1,
        itemsPerPage: 50,
        itemsPagination: null,
        itemsSort: 'downloads',
        itemsStatus: '',
        itemsQuery: '',
        itemsMinDownloads: '',
        itemsDateFrom: '',
        itemsDateTo: '',
        historyByKind: new Map(),
        historyPaginationByKind: new Map(),
        currentRunByKind: new Map(),
        runItemsById: new Map(),
        pendingRunIdByKind: new Map(),
        charts: new Map(),
        requestSerial: 0,
        detailRequestSerial: 0,
        historyRequestSerial: 0,
        itemsRequestSerial: 0,
    };

    const elements = {};
    let searchTimer = null;

    document.addEventListener('DOMContentLoaded', () => {
        cacheElements();
        bindEvents();
        applyDatePreset('2d', { reload: false });
        const params = new URLSearchParams(window.location?.search || '');
        const initialKind = SUPPORTED_KINDS.includes(params.get('kind')) ? params.get('kind') : 'pdf';
        const initialRunId = params.get('run_id');
        if (initialRunId) state.pendingRunIdByKind.set(initialKind, initialRunId);
        switchKind(initialKind);
    });

    function cacheElements() {
        [
            'active-kind-label', 'upload-title', 'upload-hint', 'analysis-upload-form',
            'analysis-file-input', 'file-selection-title', 'file-selection-meta',
            'analysis-submit-button', 'analysis-status', 'analysis-current-section',
            'current-analysis-title', 'current-analysis-meta', 'download-source-button',
            'analysis-metric-grid', 'analysis-keyword-cloud', 'analysis-keyword-list',
            'analysis-trend-chart', 'trend-title', 'trend-unit-note', 'analysis-topic-table',
            'analysis-top-item-table', 'analysis-run-id', 'analysis-run-hash',
            'analysis-run-version', 'history-title', 'history-count', 'analysis-history-list',
            'history-prev-button', 'history-next-button', 'history-pagination-label',
            'load-items-button', 'items-total-count', 'items-search-input', 'items-status-filter',
            'items-min-downloads', 'items-sort-select', 'items-per-page-select',
            'items-date-from', 'items-date-to',
            'items-prev-button', 'items-next-button', 'items-pagination-label',
        ].forEach((id) => { elements[id] = document.getElementById(id); });
    }

    function bindEvents() {
        document.querySelectorAll('[data-analysis-kind]').forEach((button) => {
            button.addEventListener('click', () => switchKind(button.dataset.analysisKind));
        });
        elements['analysis-file-input'].addEventListener('change', (event) => {
            setSelectedFile(event.target.files?.[0] || null);
        });
        const dropzone = document.querySelector('.file-dropzone');
        ['dragenter', 'dragover'].forEach((eventName) => dropzone.addEventListener(eventName, (event) => {
            event.preventDefault();
            dropzone.classList.add('is-dragging');
        }));
        ['dragleave', 'drop'].forEach((eventName) => dropzone.addEventListener(eventName, (event) => {
            event.preventDefault();
            dropzone.classList.remove('is-dragging');
        }));
        dropzone.addEventListener('drop', (event) => {
            const file = event.dataTransfer?.files?.[0];
            if (!file) return;
            setSelectedFile(file);
        });
        elements['analysis-upload-form'].addEventListener('submit', submitAnalysis);
        elements['analysis-history-list'].addEventListener('click', (event) => {
            const row = event.target.closest('[data-run-id]');
            if (row) loadRunDetail(row.dataset.runId);
        });
        elements['history-prev-button'].addEventListener('click', () => changeHistoryPage(-1));
        elements['history-next-button'].addEventListener('click', () => changeHistoryPage(1));
        elements['download-source-button'].addEventListener('click', downloadCurrentSource);
        elements['load-items-button'].addEventListener('click', () => loadCurrentItems());
        elements['items-prev-button']?.addEventListener('click', () => changeItemsPage(-1));
        elements['items-next-button']?.addEventListener('click', () => changeItemsPage(1));
        elements['items-sort-select']?.addEventListener('change', () => {
            state.itemsSort = elements['items-sort-select'].value || 'downloads';
            state.itemsPage = 1;
            refreshItemsView();
        });
        elements['items-status-filter']?.addEventListener('change', () => {
            state.itemsStatus = elements['items-status-filter'].value || '';
            state.itemsPage = 1;
            refreshItemsView();
        });
        elements['items-per-page-select']?.addEventListener('change', () => {
            state.itemsPerPage = Number(elements['items-per-page-select'].value) || 50;
            state.itemsPage = 1;
            refreshItemsView();
        });
        const onDateInputChange = () => {
            state.itemsDateFrom = elements['items-date-from']?.value?.trim() || '';
            state.itemsDateTo = elements['items-date-to']?.value?.trim() || '';
            syncPresetHighlight();
            state.itemsPage = 1;
            refreshItemsView();
        };
        elements['items-date-from']?.addEventListener('change', onDateInputChange);
        elements['items-date-to']?.addEventListener('change', onDateInputChange);
        document.querySelectorAll('[data-date-preset]').forEach((button) => {
            button.addEventListener('click', () => applyDatePreset(button.dataset.datePreset));
        });
        const scheduleItemFilterReload = () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {
                state.itemsQuery = elements['items-search-input']?.value?.trim() || '';
                state.itemsMinDownloads = elements['items-min-downloads']?.value?.trim() || '';
                state.itemsPage = 1;
                refreshItemsView();
            }, 150);
        };
        elements['items-search-input']?.addEventListener('input', scheduleItemFilterReload);
        elements['items-min-downloads']?.addEventListener('input', scheduleItemFilterReload);
        elements['analysis-top-item-table']?.addEventListener('click', async (event) => {
            const resetBtn = event.target.closest('[data-reset-items-filters]');
            if (resetBtn) {
                resetAllItemFilters();
                return;
            }
            const sortBtn = event.target.closest('[data-sort-toggle]');
            if (sortBtn) {
                toggleColumnSort(sortBtn.dataset.sortToggle);
                return;
            }
            const copyBtn = event.target.closest('[data-copy-name]');
            if (copyBtn) {
                const name = copyBtn.dataset.copyName || '';
                try {
                    if (navigator?.clipboard?.writeText) await navigator.clipboard.writeText(name);
                    copyBtn.textContent = '已复制';
                    setTimeout(() => { copyBtn.textContent = '复制'; }, 1200);
                } catch {
                    setStatus('复制失败，请手动复制文件名。', 'error');
                }
            }
        });
    }

    function localDateString(offsetDays = 0) {
        const now = new Date();
        now.setDate(now.getDate() + offsetDays);
        const year = now.getFullYear();
        const month = String(now.getMonth() + 1).padStart(2, '0');
        const day = String(now.getDate()).padStart(2, '0');
        return `${year}-${month}-${day}`;
    }

    function presetDateRange(preset) {
        if (preset === '1d') return [localDateString(0), localDateString(0)];
        if (preset === '2d') return [localDateString(-1), localDateString(0)];
        if (preset === '3d') return [localDateString(-2), localDateString(0)];
        if (preset === '7d') return [localDateString(-6), localDateString(0)];
        if (preset === 'all') return ['', ''];
        return null;
    }

    function syncPresetHighlight() {
        const from = state.itemsDateFrom || '';
        const to = state.itemsDateTo || '';
        document.querySelectorAll('[data-date-preset]').forEach((button) => {
            const range = presetDateRange(button.dataset.datePreset);
            const active = Boolean(range && range[0] === from && range[1] === to);
            button.classList.toggle('is-active', active);
        });
    }

    function applyDatePreset(preset, { reload = true } = {}) {
        const range = presetDateRange(preset);
        if (!range) return;
        state.itemsDateFrom = range[0];
        state.itemsDateTo = range[1];
        if (elements['items-date-from']) elements['items-date-from'].value = range[0];
        if (elements['items-date-to']) elements['items-date-to'].value = range[1];
        syncPresetHighlight();
        state.itemsPage = 1;
        if (reload) refreshItemsView();
    }

    function resetAllItemFilters() {
        state.itemsQuery = '';
        state.itemsStatus = '';
        state.itemsMinDownloads = '';
        if (elements['items-search-input']) elements['items-search-input'].value = '';
        if (elements['items-status-filter']) elements['items-status-filter'].value = '';
        if (elements['items-min-downloads']) elements['items-min-downloads'].value = '';
        applyDatePreset('all', { reload: true });
    }

    function toggleColumnSort(column) {
        const toggles = {
            downloads: state.itemsSort === 'downloads' ? 'downloads_asc' : 'downloads',
            upload_time: state.itemsSort === 'latest' ? 'oldest' : 'latest',
            size: state.itemsSort === 'size_desc' ? 'size_asc' : 'size_desc',
            duration: state.itemsSort === 'duration_desc' ? 'duration_asc' : 'duration_desc',
        };
        const nextSort = toggles[column];
        if (!nextSort) return;
        state.itemsSort = nextSort;
        if (elements['items-sort-select']) {
            const hasOption = [...elements['items-sort-select'].options].some(o => o.value === nextSort);
            if (hasOption) elements['items-sort-select'].value = nextSort;
        }
        state.itemsPage = 1;
        refreshItemsView();
    }

    function switchKind(kind) {
        if (!SUPPORTED_KINDS.includes(kind)) return;
        state.requestSerial += 1;
        state.detailRequestSerial += 1;
        state.itemsRequestSerial += 1;
        state.kind = kind;
        state.historyPage = 1;
        state.itemsPage = 1;
        state.itemsPagination = null;
        state.selectedFile = null;
        elements['analysis-file-input'].value = '';
        setSelectedFile(null);
        setBusy(false);
        document.querySelectorAll('[data-analysis-kind]').forEach((button) => {
            const active = button.dataset.analysisKind === kind;
            button.classList.toggle('is-active', active);
            button.setAttribute('aria-selected', String(active));
        });
        const meta = KIND_META[kind] || KIND_META.pdf;
        elements['active-kind-label'].textContent = meta.label;
        elements['upload-title'].textContent = `上传${meta.shortLabel} Tab 的 JSON`;
        elements['upload-hint'].textContent = meta.uploadHint;
        elements['history-title'].textContent = `当前 Tab 的${meta.shortLabel}分析批次`;
        const existingRun = state.currentRunByKind.get(kind) || null;
        renderCurrent(existingRun);
        if (existingRun?.run?.id && !state.runItemsById.has(existingRun.run.id)) {
            loadCurrentItems();
        }
        const pendingRunId = state.pendingRunIdByKind.get(kind);
        if (pendingRunId) {
            state.pendingRunIdByKind.delete(kind);
            loadRunDetail(pendingRunId);
        }
        const cachedHistory = state.historyByKind.get(kind);
        if (cachedHistory) {
            state.historyPagination = state.historyPaginationByKind.get(kind) || null;
            renderHistory(cachedHistory, state.historyPagination);
        }
        loadHistory({ autoOpen: !pendingRunId && !existingRun, silent: Boolean(cachedHistory) });
    }

    function setSelectedFile(file) {
        state.selectedFile = file;
        if (!file) {
            elements['file-selection-title'].textContent = '选择 JSON 文件';
            elements['file-selection-meta'].textContent = '或将文件拖到这里；文件类型会再次由服务端校验';
            return;
        }
        elements['file-selection-title'].textContent = file.name || '已选择 JSON 文件';
        elements['file-selection-meta'].textContent = `${formatBytes(file.size)} · 等待分析`;
    }

    async function submitAnalysis(event) {
        event.preventDefault();
        if (!state.selectedFile) {
            setStatus('请先选择 JSON 文件。', 'error');
            return;
        }
        const kindAtRequest = state.kind;
        const fileAtRequest = state.selectedFile;
        const serial = ++state.requestSerial;
        setBusy(true);
        setStatus('正在校验、分析并写入结构化历史…');
        const formData = new FormData();
        formData.append('kind', kindAtRequest);
        formData.append('file', fileAtRequest);
        try {
            const response = await fetch(`${apiBaseUrl()}/zsxq-analysis/runs`, {
                method: 'POST',
                credentials: 'include',
                headers: authHeaders(),
                body: formData,
            });
            const payload = await readJson(response);
            if (!response.ok || !payload.success) throw new Error(payload?.error?.message || '分析失败');
            if (serial !== state.requestSerial || kindAtRequest !== state.kind) return;
            const detail = payload.data;
            state.currentRunByKind.set(kindAtRequest, detail);
            if (detail?.run?.id && Array.isArray(detail.items)) {
                state.runItemsById.set(detail.run.id, detail.items);
            }
            state.itemsPage = 1;
            renderCurrent(detail);
            setStatus('分析完成，已生成新的独立批次。', 'success');
            if (!state.runItemsById.has(detail?.run?.id)) loadCurrentItems();
            await loadHistory({ autoOpen: false, silent: true });
        } catch (error) {
            if (serial !== state.requestSerial || kindAtRequest !== state.kind) return;
            setStatus(error.message || '分析失败，请稍后重试。', 'error');
        } finally {
            if (serial === state.requestSerial && kindAtRequest === state.kind) setBusy(false);
        }
    }

    async function loadHistory({ autoOpen = true, silent = false } = {}) {
        const kindAtRequest = state.kind;
        const pageAtRequest = state.historyPage;
        const serial = ++state.historyRequestSerial;
        const includeLatest = Boolean(autoOpen && pageAtRequest === 1 && !state.currentRunByKind.get(kindAtRequest));
        const params = new URLSearchParams({
            kind: kindAtRequest,
            page: String(pageAtRequest),
            per_page: String(state.historyPerPage),
        });
        if (includeLatest) params.set('include_latest', '1');
        if (!silent) renderHistoryLoading();
        try {
            const response = await fetch(`${apiBaseUrl()}/zsxq-analysis/runs?${params}`, {
                credentials: 'include',
                headers: authHeaders(),
            });
            const payload = await readJson(response);
            if (!response.ok || !payload.success) throw new Error(payload?.error?.message || '历史读取失败');
            if (serial !== state.historyRequestSerial || kindAtRequest !== state.kind || pageAtRequest !== state.historyPage) return;
            const data = payload.data || {};
            state.historyByKind.set(kindAtRequest, data.items || []);
            state.historyPagination = data.pagination || null;
            state.historyPaginationByKind.set(kindAtRequest, state.historyPagination);
            renderHistory(data.items || [], data.pagination || null);
            const latestDetail = data.latest_detail;
            if (autoOpen && pageAtRequest === 1 && !state.currentRunByKind.get(kindAtRequest)) {
                if (latestDetail?.run?.id && latestDetail.run.kind === kindAtRequest) {
                    state.currentRunByKind.set(kindAtRequest, latestDetail);
                    if (Array.isArray(latestDetail.items)) {
                        state.runItemsById.set(latestDetail.run.id, latestDetail.items);
                    }
                    state.itemsPage = 1;
                    renderCurrent(latestDetail);
                    if (!state.runItemsById.has(latestDetail.run.id)) loadCurrentItems();
                } else if ((data.items || []).length > 0) {
                    loadRunDetail(data.items[0].id);
                }
            }
        } catch (error) {
            if (serial !== state.historyRequestSerial || kindAtRequest !== state.kind || pageAtRequest !== state.historyPage) return;
            elements['analysis-history-list'].innerHTML = '';
            const empty = document.createElement('div');
            empty.className = 'history-empty';
            empty.textContent = error.message || '历史读取失败，请稍后重试。';
            elements['analysis-history-list'].appendChild(empty);
        }
    }

    async function loadRunDetail(runId) {
        const kindAtRequest = state.kind;
        const serial = ++state.detailRequestSerial;
        setStatus('正在打开历史批次…');
        try {
            const response = await fetch(`${apiBaseUrl()}/zsxq-analysis/runs/${encodeURIComponent(runId)}?include_items=1`, {
                credentials: 'include',
                headers: authHeaders(),
            });
            const payload = await readJson(response);
            if (serial !== state.detailRequestSerial || kindAtRequest !== state.kind) return;
            if (!response.ok || !payload.success) throw new Error(payload?.error?.message || '批次读取失败');
            if (payload.data?.run?.kind !== kindAtRequest) throw new Error('该批次不属于当前 Tab');
            state.currentRunByKind.set(kindAtRequest, payload.data);
            if (Array.isArray(payload.data?.items)) {
                state.runItemsById.set(runId, payload.data.items);
            }
            state.itemsPage = 1;
            renderCurrent(payload.data);
            setStatus('已打开历史批次。', 'success');
            if (!state.runItemsById.has(runId)) loadCurrentItems();
        } catch (error) {
            if (serial !== state.detailRequestSerial || kindAtRequest !== state.kind) return;
            setStatus(error.message || '批次读取失败，请稍后重试。', 'error');
        }
    }

    async function downloadCurrentSource() {
        const detail = state.currentRunByKind.get(state.kind);
        const runId = detail?.run?.id;
        if (!runId) return;
        const button = elements['download-source-button'];
        button.disabled = true;
        try {
            const response = await fetch(`${apiBaseUrl()}/zsxq-analysis/runs/${encodeURIComponent(runId)}/source`, {
                credentials: 'include',
                headers: authHeaders(),
            });
            if (!response.ok) {
                const payload = await readJson(response);
                throw new Error(payload?.error?.message || '原始文件读取失败');
            }
            const blob = await response.blob();
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = detail.run.source_filename || `${state.kind}-analysis.json`;
            document.body.appendChild(link);
            link.click();
            link.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            setStatus(error.message || '原始文件读取失败。', 'error');
        } finally {
            button.disabled = false;
        }
    }

    function hasActiveItemFilters() {
        return Boolean(
            (elements['items-search-input']?.value?.trim() ?? state.itemsQuery)
            || (elements['items-status-filter']?.value ?? state.itemsStatus)
            || (elements['items-min-downloads']?.value?.trim() ?? state.itemsMinDownloads) !== ''
            || (elements['items-date-from']?.value?.trim() ?? state.itemsDateFrom)
            || (elements['items-date-to']?.value?.trim() ?? state.itemsDateTo)
        );
    }

    function refreshItemsView() {
        const runId = state.currentRunByKind.get(state.kind)?.run?.id;
        if (!runId) return;
        if (state.runItemsById.has(runId)) {
            applyClientItemFilters();
            return;
        }
        loadCurrentItems();
    }

    function itemUploadDateKey(item) {
        const raw = item?.upload_time || (item?.upload_time_text && item.upload_time_text !== '未知' ? item.upload_time_text : '');
        const match = String(raw || '').trim().match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/);
        if (!match) return '';
        return `${match[1]}-${match[2].padStart(2, '0')}-${match[3].padStart(2, '0')}`;
    }

    function itemUploadTimestamp(item) {
        const raw = item?.upload_time || (item?.upload_time_text && item.upload_time_text !== '未知' ? item.upload_time_text : '');
        if (!raw) return null;
        const ts = Date.parse(String(raw).trim().replace(' ', 'T'));
        return Number.isNaN(ts) ? null : ts;
    }

    function compareItemsBySort(a, b, sortVal) {
        const dlDiff = (Number(b.download_count) || 0) - (Number(a.download_count) || 0);
        const idxDiff = (Number(a.item_index) || 0) - (Number(b.item_index) || 0);
        if (sortVal === 'downloads' || sortVal === 'downloads_desc') return dlDiff || idxDiff;
        if (sortVal === 'downloads_asc') return -dlDiff || idxDiff;
        if (sortVal === 'size_desc') return ((Number(b.file_size_bytes) || 0) - (Number(a.file_size_bytes) || 0)) || dlDiff || idxDiff;
        if (sortVal === 'size_asc') return ((Number(a.file_size_bytes) || 0) - (Number(b.file_size_bytes) || 0)) || idxDiff;
        if (sortVal === 'duration_desc') return ((Number(b.duration_seconds) || 0) - (Number(a.duration_seconds) || 0)) || dlDiff || idxDiff;
        if (sortVal === 'duration_asc') return ((Number(a.duration_seconds) || 0) - (Number(b.duration_seconds) || 0)) || idxDiff;
        if (sortVal === 'latest' || sortVal === 'upload_time_desc' || sortVal === 'oldest' || sortVal === 'upload_time_asc') {
            const ta = itemUploadTimestamp(a);
            const tb = itemUploadTimestamp(b);
            if (ta === null && tb === null) return dlDiff || idxDiff;
            if (ta === null) return 1;
            if (tb === null) return -1;
            const timeDiff = (sortVal === 'oldest' || sortVal === 'upload_time_asc') ? (ta - tb) : (tb - ta);
            return timeDiff || dlDiff || idxDiff;
        }
        return idxDiff;
    }

    function applyClientItemFilters() {
        const detail = state.currentRunByKind.get(state.kind);
        const runId = detail?.run?.id;
        if (!runId || !state.runItemsById.has(runId)) return false;
        const allItems = state.runItemsById.get(runId) || [];
        const sortVal = elements['items-sort-select']?.value || state.itemsSort || 'downloads';
        const statusVal = elements['items-status-filter']?.value ?? state.itemsStatus ?? '';
        const queryVal = (elements['items-search-input']?.value?.trim() ?? state.itemsQuery ?? '').toLowerCase();
        const minDownloadsRaw = elements['items-min-downloads']?.value?.trim() ?? state.itemsMinDownloads ?? '';
        const minDownloadsVal = minDownloadsRaw !== '' ? Number(minDownloadsRaw) : null;
        const dateFromVal = elements['items-date-from']?.value?.trim() ?? state.itemsDateFrom ?? '';
        const dateToVal = elements['items-date-to']?.value?.trim() ?? state.itemsDateTo ?? '';
        const perPageVal = Math.max(1, Number(elements['items-per-page-select']?.value) || state.itemsPerPage || 50);

        const filtered = allItems.filter((item) => {
            if (statusVal && item.status !== statusVal) return false;
            if (minDownloadsVal !== null && !Number.isNaN(minDownloadsVal) && (Number(item.download_count) || 0) < minDownloadsVal) {
                return false;
            }
            if (queryVal) {
                const haystack = `${item.name || ''} ${item.group_name || ''} ${item.topic_id || ''}`.toLowerCase();
                if (!haystack.includes(queryVal)) return false;
            }
            if (dateFromVal || dateToVal) {
                const dateKey = itemUploadDateKey(item);
                if (!dateKey) return false;
                if (dateFromVal && dateKey < dateFromVal) return false;
                if (dateToVal && dateKey > dateToVal) return false;
            }
            return true;
        });

        filtered.sort((a, b) => compareItemsBySort(a, b, sortVal));
        const total = filtered.length;
        const pages = total ? Math.ceil(total / perPageVal) : 0;
        const page = pages ? Math.min(Math.max(1, state.itemsPage || 1), pages) : 1;
        state.itemsPage = page;
        const start = (page - 1) * perPageVal;
        const pagedItems = filtered.slice(start, start + perPageVal);
        state.itemsPagination = {
            page,
            per_page: perPageVal,
            total,
            pages,
            has_prev: page > 1,
            has_next: page < pages,
        };
        renderTopItems(pagedItems, state.itemsPagination);
        if (elements['load-items-button']) {
            elements['load-items-button'].disabled = false;
            elements['load-items-button'].textContent = '刷新明细';
        }
        return true;
    }

    async function loadCurrentItems() {
        const detail = state.currentRunByKind.get(state.kind);
        const runId = detail?.run?.id;
        if (!runId) return;
        const kindAtRequest = state.kind;
        const serial = ++state.itemsRequestSerial;
        const ownsRequest = () => (
            serial === state.itemsRequestSerial
            && kindAtRequest === state.kind
            && state.currentRunByKind.get(kindAtRequest)?.run?.id === runId
        );
        const button = elements['load-items-button'];
        button.disabled = true;
        button.textContent = '正在读取…';
        try {
            const sortVal = elements['items-sort-select']?.value || state.itemsSort || 'downloads';
            const statusVal = elements['items-status-filter']?.value ?? state.itemsStatus ?? '';
            const queryVal = elements['items-search-input']?.value?.trim() ?? state.itemsQuery ?? '';
            const minDownloadsVal = elements['items-min-downloads']?.value?.trim() ?? state.itemsMinDownloads ?? '';
            const dateFromVal = elements['items-date-from']?.value?.trim() ?? state.itemsDateFrom ?? '';
            const dateToVal = elements['items-date-to']?.value?.trim() ?? state.itemsDateTo ?? '';
            const perPageVal = Number(elements['items-per-page-select']?.value) || state.itemsPerPage || 50;
            const params = new URLSearchParams({
                page: String(state.itemsPage || 1),
                per_page: String(perPageVal),
                sort: sortVal,
            });
            if (statusVal) params.set('status', statusVal);
            if (queryVal) params.set('q', queryVal);
            if (minDownloadsVal !== '') params.set('min_downloads', minDownloadsVal);
            if (dateFromVal) params.set('date_from', dateFromVal);
            if (dateToVal) params.set('date_to', dateToVal);
            const response = await fetch(`${apiBaseUrl()}/zsxq-analysis/runs/${encodeURIComponent(runId)}/items?${params}`, {
                credentials: 'include',
                headers: authHeaders(),
            });
            const payload = await readJson(response);
            if (!response.ok || !payload.success) throw new Error(payload?.error?.message || '文件列表读取失败');
            if (!ownsRequest()) return;
            state.itemsPagination = payload.data?.pagination || null;
            renderTopItems(payload.data?.items || [], state.itemsPagination);
            button.textContent = `已加载 ${payload.data?.items?.length || 0} 条文件`;
        } catch (error) {
            if (!ownsRequest()) return;
            button.textContent = '文件列表读取失败';
            setStatus(error.message || '文件列表读取失败。', 'error');
        } finally {
            if (ownsRequest()) button.disabled = false;
        }
    }

    function changeItemsPage(delta) {
        const next = (state.itemsPage || 1) + delta;
        const pages = state.itemsPagination?.pages || 1;
        if (next < 1 || next > pages) return;
        state.itemsPage = next;
        refreshItemsView();
    }

    function renderCurrent(detail) {
        const run = detail?.run;
        if (!run || run.kind !== state.kind) {
            elements['current-analysis-title'].textContent = '还没有打开分析结果';
            elements['current-analysis-meta'].textContent = '上传文件或从历史中选择一个批次。';
            elements['analysis-metric-grid'].innerHTML = '';
            elements['analysis-keyword-cloud'].innerHTML = '<div class="keyword-empty">等待当前 Tab 的分析结果</div>';
            elements['analysis-keyword-list'].innerHTML = '';
            elements['analysis-topic-table'].innerHTML = '<div class="table-empty">暂无主题聚合</div>';
            elements['analysis-top-item-table'].innerHTML = '<div class="table-empty">暂无热度排行</div>';
            if (elements['items-total-count']) elements['items-total-count'].textContent = '0 条';
            if (elements['items-pagination-label']) elements['items-pagination-label'].textContent = '第 1 页';
            if (elements['items-prev-button']) elements['items-prev-button'].disabled = true;
            if (elements['items-next-button']) elements['items-next-button'].disabled = true;
            elements['analysis-run-id'].textContent = '-';
            elements['analysis-run-hash'].textContent = '-';
            elements['analysis-run-version'].textContent = '-';
            elements['download-source-button'].disabled = true;
            elements['load-items-button'].disabled = false;
            elements['load-items-button'].textContent = '刷新明细';
            clearChart('trend');
            return;
        }
        const meta = KIND_META[run.kind] || KIND_META.pdf;
        const isAudio = state.kind === 'audio';
        const runStatusLabel = ({
            completed: '分析完成',
            queued: '后台队列入库中（已可查看）',
            persisting: '正在写入数据库（已可查看）',
        })[run.status] || run.status;
        elements['current-analysis-title'].textContent = run.source_filename || '未命名分析批次';
        elements['current-analysis-meta'].textContent = `${formatDateTime(run.created_at)} · ${meta.shortLabel} · ${runStatusLabel}`;
        elements['download-source-button'].disabled = !run.source_available;
        elements['load-items-button'].disabled = false;
        elements['load-items-button'].textContent = '刷新明细';
        elements['analysis-run-id'].textContent = run.id || '-';
        elements['analysis-run-hash'].textContent = run.source_sha256_prefix || '-';
        elements['analysis-run-version'].textContent = run.analysis_version || '-';
        renderMetrics(run);
        renderKeywords(detail.keywords || []);
        renderTopics(detail.topics || []);
        if (Array.isArray(detail.items)) {
            state.runItemsById.set(run.id, detail.items);
        }
        if (!applyClientItemFilters()) {
            renderTopItems(detail.top_items || [], {
                page: 1,
                per_page: (detail.top_items || []).length || 20,
                total: run.item_count || (detail.top_items || []).length,
                pages: 1,
                has_prev: false,
                has_next: false,
            });
        }
        renderTrend(detail.timeline || [], isAudio);
        document.querySelectorAll('.history-row').forEach((row) => row.classList.toggle('is-current', row.dataset.runId === run.id));
    }

    function renderMetrics(run) {
        const meta = KIND_META[run.kind] || KIND_META.pdf;
        const isAudio = state.kind === 'audio';
        const durationBuckets = Object.fromEntries(
            (run.duration_distribution || []).map((bucket) => [bucket.key, Number(bucket.count) || 0]),
        );
        const metrics = isAudio
            ? [
                ['音频数量', formatNumber(run.item_count), `${formatNumber(run.done_count)} 已下载`],
                ['主题数', formatNumber(run.unique_topic_count), '按 topicId 聚合'],
                ['总时长', formatDuration(run.total_duration_seconds), `${formatNumber(run.duration_nonzero_count)} 条有时长`],
                ['平均时长', formatDuration(run.duration_avg_seconds), `中位 ${formatDuration(run.duration_median_seconds)}`],
                ['时长分布', `${formatNumber(durationBuckets.short)} / ${formatNumber(durationBuckets.medium)} / ${formatNumber(durationBuckets.long)}`, `短 / 中 / 长 · ${formatNumber(durationBuckets.unknown)} 条未知`],
                ['下载总数', formatNumber(run.total_download_count), `最高 ${formatNumber(run.download_count_max)}`],
                ['数据日期', formatPeriod(run.period_start, run.period_end), '来源 uploadTime'],
            ]
            : [
                [meta.countLabel, formatNumber(run.item_count), `${formatNumber(run.done_count)} 已下载`],
                ['主题数', formatNumber(run.unique_topic_count), '按 topicId 聚合'],
                ['下载总数', formatNumber(run.total_download_count), `最高 ${formatNumber(run.download_count_max)}`],
                ['平均热度', formatDecimal(run.download_count_avg), `中位 ${formatDecimal(run.download_count_median)}`],
                ['总文件大小', formatBytes(run.total_file_size_bytes), `${formatNumber(run.pending_count)} 待下载`],
                ['数据日期', formatPeriod(run.period_start, run.period_end), '来源 uploadTime'],
            ];
        elements['analysis-metric-grid'].innerHTML = '';
        metrics.forEach(([label, value, note]) => {
            const card = document.createElement('div');
            card.className = 'metric-card';
            card.innerHTML = `<span></span><strong></strong><small></small>`;
            card.querySelector('span').textContent = label;
            card.querySelector('strong').textContent = value;
            card.querySelector('small').textContent = note;
            elements['analysis-metric-grid'].appendChild(card);
        });
    }

    function renderKeywords(keywords) {
        const cloud = elements['analysis-keyword-cloud'];
        const list = elements['analysis-keyword-list'];
        cloud.innerHTML = '';
        list.innerHTML = '';
        if (!keywords.length) {
            cloud.innerHTML = '<div class="keyword-empty">文件名中暂未提取到稳定关键词</div>';
            return;
        }
        const max = Math.max(...keywords.map((item) => Number(item.item_count) || 1));
        keywords.slice(0, 35).forEach((keyword) => {
            const node = document.createElement('span');
            const ratio = (Number(keyword.item_count) || 1) / max;
            node.style.fontSize = `${12 + Math.round(ratio * 17)}px`;
            node.textContent = keyword.keyword;
            node.title = `${keyword.item_count} 个文件 · ${formatNumber(keyword.total_download_count)} 次下载`;
            cloud.appendChild(node);
        });
        keywords.slice(0, 10).forEach((keyword) => {
            const row = document.createElement('div');
            row.className = 'keyword-list-row';
            row.innerHTML = '<strong></strong><span></span>';
            row.querySelector('strong').textContent = keyword.keyword;
            row.querySelector('span').textContent = `${keyword.item_count} 文件`;
            list.appendChild(row);
        });
    }

    function renderTopics(topics) {
        const root = elements['analysis-topic-table'];
        root.innerHTML = '';
        if (!topics.length) {
            root.innerHTML = '<div class="table-empty">暂无 topicId 聚合</div>';
            return;
        }
        const table = document.createElement('table');
        table.className = 'analysis-table';
        table.innerHTML = '<thead><tr><th>主题</th><th>文件数</th><th>下载总数</th><th>代表文件</th></tr></thead><tbody></tbody>';
        const body = table.querySelector('tbody');
        topics.slice(0, 12).forEach((topic) => {
            const row = document.createElement('tr');
            row.innerHTML = '<td></td><td></td><td></td><td class="name-cell"></td>';
            row.children[0].textContent = `#${topic.rank} ${topic.topic_id}`;
            row.children[1].textContent = formatNumber(topic.item_count);
            row.children[2].textContent = formatNumber(topic.total_download_count);
            row.children[3].textContent = topic.representative_name || '-';
            body.appendChild(row);
        });
        root.appendChild(table);
    }

    function sortArrow(column) {
        if (column === 'downloads') {
            if (state.itemsSort === 'downloads' || state.itemsSort === 'downloads_desc') return ' ↓';
            if (state.itemsSort === 'downloads_asc') return ' ↑';
        }
        if (column === 'upload_time') {
            if (state.itemsSort === 'latest' || state.itemsSort === 'upload_time_desc') return ' ↓';
            if (state.itemsSort === 'oldest' || state.itemsSort === 'upload_time_asc') return ' ↑';
        }
        if (column === 'size') {
            if (state.itemsSort === 'size_desc') return ' ↓';
            if (state.itemsSort === 'size_asc') return ' ↑';
        }
        if (column === 'duration') {
            if (state.itemsSort === 'duration_desc') return ' ↓';
            if (state.itemsSort === 'duration_asc') return ' ↑';
        }
        return '';
    }

    function formatUploadDisplay(item) {
        if (item.upload_time_text && item.upload_time_text !== '未知') {
            return item.upload_time_text.replace('T', ' ').slice(0, 16);
        }
        return item.upload_time ? formatDateTime(item.upload_time) : '-';
    }

    function renderTopItems(items, pagination = null) {
        const root = elements['analysis-top-item-table'];
        root.innerHTML = '';
        const total = pagination?.total ?? items.length;
        const page = pagination?.page || 1;
        const perPage = pagination?.per_page || items.length || 50;
        const pages = pagination?.pages || 1;
        const unfilteredTotal = state.currentRunByKind.get(state.kind)?.run?.item_count;
        const showFilteredRatio = typeof unfilteredTotal === 'number' && hasActiveItemFilters() && total !== unfilteredTotal;
        if (elements['items-total-count']) {
            elements['items-total-count'].textContent = showFilteredRatio
                ? `筛出 ${formatNumber(total)} / 共 ${formatNumber(unfilteredTotal)} 条`
                : `${formatNumber(total)} 条`;
        }
        if (elements['items-pagination-label']) {
            elements['items-pagination-label'].textContent = `第 ${page} / ${Math.max(1, pages)} 页（共 ${formatNumber(total)} 条）`;
        }
        if (elements['items-prev-button']) elements['items-prev-button'].disabled = !pagination?.has_prev;
        if (elements['items-next-button']) elements['items-next-button'].disabled = !pagination?.has_next;

        if (!items.length) {
            root.innerHTML = hasActiveItemFilters()
                ? '<div class="table-empty">当前筛选条件下暂无明细数据 <button type="button" class="table-action-button" data-reset-items-filters>查看全部日期</button></div>'
                : '<div class="table-empty">当前筛选条件下暂无明细数据</div>';
            return;
        }
        const isAudio = state.kind === 'audio';
        const table = document.createElement('table');
        table.className = 'analysis-table items-table';
        const downloadsSortActive = ['downloads', 'downloads_desc', 'downloads_asc'].includes(state.itemsSort);
        const timeSortActive = ['latest', 'oldest', 'upload_time_desc', 'upload_time_asc'].includes(state.itemsSort);
        const sizeSortActive = ['size_desc', 'size_asc'].includes(state.itemsSort);
        const durationSortActive = ['duration_desc', 'duration_asc'].includes(state.itemsSort);
        table.innerHTML = `<thead><tr>
            <th>#</th>
            <th>文件标题</th>
            <th><button type="button" class="table-sort-btn${timeSortActive ? ' is-active' : ''}" data-sort-toggle="upload_time">上传时间${sortArrow('upload_time')}</button></th>
            <th><button type="button" class="table-sort-btn${downloadsSortActive ? ' is-active' : ''}" data-sort-toggle="downloads">下载量${sortArrow('downloads')}</button></th>
            <th>${isAudio
                ? `<button type="button" class="table-sort-btn${durationSortActive ? ' is-active' : ''}" data-sort-toggle="duration">时长${sortArrow('duration')}</button>`
                : `<button type="button" class="table-sort-btn${sizeSortActive ? ' is-active' : ''}" data-sort-toggle="size">大小${sortArrow('size')}</button>`}</th>
            <th>状态</th>
            <th>星球</th>
            <th>操作</th>
        </tr></thead><tbody></tbody>`;
        const body = table.querySelector('tbody');
        const offset = (page - 1) * perPage;
        items.forEach((item, index) => {
            const row = document.createElement('tr');
            const downloads = Number(item.download_count) || 0;
            const heatClass = downloads >= 30 ? ' is-hot' : downloads >= 25 ? ' is-warm' : '';
            row.innerHTML = `
                <td class="num-cell"></td>
                <td class="item-title-cell"><strong></strong><small class="item-meta-sub"></small></td>
                <td class="num-cell"></td>
                <td class="num-cell"><span class="heat-badge${heatClass}"></span></td>
                <td class="num-cell"></td>
                <td><span class="status-pill"></span></td>
                <td></td>
                <td><button type="button" class="copy-name-btn">复制</button></td>`;
            row.children[0].textContent = String(offset + index + 1);
            const titleEl = row.children[1].querySelector('strong');
            titleEl.textContent = item.name || '-';
            titleEl.title = item.name || '';
            const subParts = [];
            if (item.topic_id) subParts.push(`话题 ${item.topic_id}`);
            if (item.is_duplicate_file) subParts.push('重复文件');
            row.children[1].querySelector('.item-meta-sub').textContent = subParts.join(' · ');
            row.children[2].textContent = formatUploadDisplay(item);
            row.querySelector('.heat-badge').textContent = formatNumber(downloads);
            row.children[4].textContent = isAudio ? formatDuration(item.duration_seconds) : formatBytes(item.file_size_bytes);
            const status = row.querySelector('.status-pill');
            status.textContent = statusLabel(item.status);
            status.classList.add(item.status || '');
            row.children[6].textContent = item.group_name || '-';
            row.querySelector('.copy-name-btn').dataset.copyName = item.name || '';
            body.appendChild(row);
        });
        root.appendChild(table);
    }

    function renderTrend(timeline, isAudio) {
        elements['trend-title'].textContent = isAudio ? '上传趋势与时长' : '上传趋势与下载热度';
        elements['trend-unit-note'].textContent = isAudio ? '按日 · 小时' : '按日 · 次数';
        clearChart('trend');
        if (!window.Chart || !timeline.length) return;
        const labels = timeline.map((item) => item.date);
        const datasets = [
            { label: '文件数量', data: timeline.map((item) => item.item_count), borderColor: '#2563eb', backgroundColor: 'rgba(37,99,235,.12)', tension: .35, fill: true, yAxisID: 'y' },
            {
                label: isAudio ? '总时长（小时）' : '下载次数',
                data: timeline.map((item) => isAudio ? Math.round((item.duration_seconds || 0) / 360) / 10 : item.download_count),
                borderColor: isAudio ? '#7c3aed' : '#059669',
                backgroundColor: 'transparent',
                tension: .35,
                fill: false,
                yAxisID: 'y1',
            },
        ];
        state.charts.set('trend', new Chart(elements['analysis-trend-chart'].getContext('2d'), {
            type: 'line',
            data: { labels, datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: { legend: { labels: { color: '#475569', boxWidth: 12, font: { size: 10 } } } },
                scales: {
                    x: { grid: { display: false }, ticks: { color: '#94a3b8', font: { size: 10 }, maxTicksLimit: 8 } },
                    y: { beginAtZero: true, grid: { color: '#eef2f7' }, ticks: { color: '#94a3b8', font: { size: 10 } } },
                    y1: { beginAtZero: true, position: 'right', grid: { drawOnChartArea: false }, ticks: { color: '#94a3b8', font: { size: 10 } } },
                },
            },
        }));
    }

    function renderHistory(items, pagination) {
        elements['analysis-history-list'].innerHTML = '';
        elements['history-count'].textContent = `${formatNumber(pagination?.total || 0)} 个批次`;
        if (!items.length) {
            elements['analysis-history-list'].innerHTML = '<div class="history-empty">当前 Tab 还没有历史分析。上传第一个 JSON 开始建立可追溯记录。</div>';
        } else {
            items.forEach((item) => {
                const row = document.createElement('div');
                row.className = 'history-row';
                row.dataset.runId = item.id;
                row.innerHTML = `
                    <div class="history-primary"><strong></strong><span></span></div>
                    <div class="history-stat"><strong></strong><span>文件</span></div>
                    <div class="history-stat"><strong></strong><span>已下载</span></div>
                    <div class="history-stat"><strong></strong><span>下载总数</span></div>
                    <span class="history-open">打开 <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></span>`;
                row.querySelector('.history-primary strong').textContent = item.source_filename || '未命名 JSON';
                row.querySelector('.history-primary span').textContent = `${formatDateTime(item.created_at)} · SHA ${item.source_sha256_prefix || '-'}`;
                row.querySelectorAll('.history-stat strong')[0].textContent = formatNumber(item.item_count);
                row.querySelectorAll('.history-stat strong')[1].textContent = formatNumber(item.done_count);
                row.querySelectorAll('.history-stat strong')[2].textContent = formatNumber(item.total_download_count);
                elements['analysis-history-list'].appendChild(row);
            });
        }
        const currentId = state.currentRunByKind.get(state.kind)?.run?.id;
        document.querySelectorAll('.history-row').forEach((row) => row.classList.toggle('is-current', row.dataset.runId === currentId));
        const currentPage = pagination?.page || 1;
        const pages = pagination?.pages || 0;
        elements['history-pagination-label'].textContent = pages ? `第 ${currentPage} / ${pages} 页` : '第 1 页';
        elements['history-prev-button'].disabled = !pagination?.has_prev;
        elements['history-next-button'].disabled = !pagination?.has_next;
    }

    function renderHistoryLoading() {
        elements['analysis-history-list'].innerHTML = '<div class="history-empty"><i class="fa-solid fa-circle-notch fa-spin" aria-hidden="true"></i> 正在读取当前 Tab 历史…</div>';
    }

    function changeHistoryPage(delta) {
        const next = state.historyPage + delta;
        const pages = state.historyPagination?.pages || 1;
        if (next < 1 || next > pages) return;
        state.historyPage = next;
        loadHistory();
    }

    function clearChart(name) {
        const chart = state.charts.get(name);
        if (chart) chart.destroy();
        state.charts.delete(name);
    }

    function setBusy(busy) {
        elements['analysis-submit-button'].disabled = busy;
        elements['analysis-submit-button'].innerHTML = busy
            ? '<i class="fa-solid fa-circle-notch fa-spin" aria-hidden="true"></i>正在分析…'
            : '<i class="fa-solid fa-wand-magic-sparkles" aria-hidden="true"></i>开始分析并入库';
    }

    function setStatus(message, tone = '') {
        elements['analysis-status'].textContent = message;
        elements['analysis-status'].className = `analysis-status${tone ? ` is-${tone}` : ''}`;
    }

    function authHeaders() {
        const token = localStorage.getItem('access_token');
        return token ? { Authorization: `Bearer ${token}`, Accept: 'application/json' } : { Accept: 'application/json' };
    }

    function apiBaseUrl() {
        const configured = (window.API_BASE_URL || window.CONFIG?.API_BASE_URL || '/api/v1').replace(/\/$/, '');
        if (window.location?.port === '5001' && /^https?:\/\/(localhost|127\.0\.0\.1):5001\/api\/v1$/.test(configured)) {
            return '/api/v1';
        }
        return configured;
    }

    async function readJson(response) {
        const type = response.headers.get('content-type') || '';
        if (!type.includes('application/json')) throw new Error(`接口返回异常（HTTP ${response.status}）`);
        return response.json();
    }

    function formatNumber(value) { return new Intl.NumberFormat('zh-CN').format(Number(value) || 0); }
    function formatDecimal(value) { return (Number(value) || 0).toLocaleString('zh-CN', { maximumFractionDigits: 1 }); }
    function formatBytes(value) {
        const bytes = Number(value) || 0;
        if (bytes < 1024) return `${formatNumber(bytes)} B`;
        const units = ['KB', 'MB', 'GB', 'TB'];
        let size = bytes / 1024;
        let unit = units[0];
        for (let index = 0; size >= 1024 && index < units.length - 1; index += 1) { size /= 1024; unit = units[index + 1]; }
        return `${size.toLocaleString('zh-CN', { maximumFractionDigits: 1 })} ${unit}`;
    }
    function formatDuration(value) {
        const seconds = Math.max(0, Math.round(Number(value) || 0));
        if (seconds < 60) return `${seconds} 秒`;
        const minutes = Math.floor(seconds / 60);
        if (minutes < 60) return `${minutes} 分钟`;
        const hours = Math.floor(minutes / 60);
        const rest = minutes % 60;
        return rest ? `${hours} 小时 ${rest} 分` : `${hours} 小时`;
    }
    function formatDateTime(value) {
        if (!value) return '-';
        const date = new Date(value);
        return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
    }
    function formatPeriod(start, end) {
        if (!start && !end) return '-';
        const first = start ? String(start).slice(0, 10) : '?';
        const last = end ? String(end).slice(0, 10) : '?';
        return first === last ? first : `${first} 至 ${last}`;
    }
    function statusLabel(status) { return ({ done: '已下载', pending: '待下载', failed: '失败', processing: '处理中' })[status] || status || '-'; }
})();
