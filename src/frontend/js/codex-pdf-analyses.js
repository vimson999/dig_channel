(() => {
    'use strict';

    const PAGE_SIZE = 20;
    const state = {
        page: 1,
        pages: 1,
        selectedRunId: null,
        items: [],
        detailCache: new Map(),
        historyCache: new Map(),
        requestSerial: 0,
    };

    const nodes = {
        status: document.getElementById('archive-status'),
        history: document.getElementById('history-list'),
        historyCount: document.getElementById('history-count'),
        pageLabel: document.getElementById('history-page-label'),
        prev: document.getElementById('history-prev'),
        next: document.getElementById('history-next'),
        empty: document.getElementById('report-empty'),
        content: document.getElementById('report-content'),
    };

    const apiRoot = () => {
        const configured = (window.API_BASE_URL || (
            ['localhost', '127.0.0.1'].includes(window.location.hostname)
                ? `http://${window.location.hostname === '127.0.0.1' ? '127.0.0.1' : 'localhost'}:5001/api/v1`
                : '/api/v1'
        )).replace(/\/$/, '');
        if (window.location?.port === '5001' && /^https?:\/\/(localhost|127\.0\.0\.1):5001\/api\/v1$/.test(configured)) {
            return '/api/v1';
        }
        return configured;
    };

    const authHeaders = () => {
        const token = localStorage.getItem('access_token');
        return token ? { Authorization: `Bearer ${token}`, Accept: 'application/json' } : { Accept: 'application/json' };
    };

    const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (character) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[character]));

    const formatNumber = (value) => {
        const number = Number(value);
        return Number.isFinite(number) ? new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 }).format(number) : '—';
    };

    const formatDate = (value) => {
        if (!value) return '未提供';
        const date = new Date(value);
        return Number.isNaN(date.getTime()) ? String(value) : new Intl.DateTimeFormat('zh-CN', {
            year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
        }).format(date);
    };

    const shortVersion = (value) => {
        const raw = String(value || '').trim();
        const match = raw.match(/\/(v\d+.*)$/i);
        return match ? match[1] : raw || 'v1';
    };

    const status = (message = '', isError = false) => {
        nodes.status.textContent = message;
        nodes.status.classList.toggle('is-error', Boolean(isError));
    };

    async function copyText(text, button) {
        if (!text) return;
        try {
            if (navigator.clipboard?.writeText) {
                await navigator.clipboard.writeText(text);
            } else {
                const textarea = document.createElement('textarea');
                textarea.value = text;
                textarea.style.position = 'fixed';
                textarea.style.opacity = '0';
                document.body.appendChild(textarea);
                textarea.select();
                document.execCommand('copy');
                textarea.remove();
            }
            if (button) {
                const original = button.innerHTML;
                button.classList.add('is-copied');
                button.innerHTML = '<i class="fa-solid fa-check" aria-hidden="true"></i> 已复制';
                window.setTimeout(() => {
                    button.classList.remove('is-copied');
                    button.innerHTML = original;
                }, 1500);
            }
        } catch (_) {
            /* Clipboard unavailable in insecure/restricted context */
        }
    }

    async function requestJson(url) {
        const response = await fetch(url, {
            method: 'GET',
            credentials: 'include',
            headers: authHeaders(),
            cache: 'no-store',
        });
        let payload = null;
        try { payload = await response.json(); } catch (_) { /* handled below */ }
        if (!response.ok || !payload?.success) {
            throw new Error(payload?.error?.message || `读取失败（HTTP ${response.status}）`);
        }
        return payload.data || {};
    }

    function renderHistory(items, pagination) {
        state.items = items;
        state.pages = pagination?.pages || 1;
        nodes.historyCount.textContent = formatNumber(pagination?.total || 0);
        nodes.pageLabel.textContent = `第 ${state.page} / ${state.pages} 页`;
        nodes.prev.disabled = !pagination?.has_prev;
        nodes.next.disabled = !pagination?.has_next;

        if (!items.length) {
            nodes.history.innerHTML = '<div class="empty-state">还没有保存的 Codex PDF 分析。</div>';
            return;
        }

        nodes.history.innerHTML = items.map((run) => {
            const ver = shortVersion(run.analysis_version);
            const headline = run.selected_candidate_title || run.source_filename;
            return `
                <button type="button" class="history-item ${run.id === state.selectedRunId ? 'is-active' : ''}" data-run-id="${escapeHtml(run.id)}">
                    <span class="history-item-top">
                        <span class="history-item-date">${escapeHtml(formatDate(run.completed_at || run.created_at))}</span>
                        <span class="version-chip ${/^v2/i.test(ver) ? 'is-v2' : ''}" title="${escapeHtml(run.analysis_version)}">${escapeHtml(ver)}</span>
                    </span>
                    <span class="history-item-headline" title="${escapeHtml(headline)}">${escapeHtml(headline)}</span>
                    <span class="history-item-file" title="${escapeHtml(run.source_filename)}">${escapeHtml(run.source_filename)}</span>
                    <span class="history-item-meta">
                        <span><i class="fa-regular fa-file-pdf" aria-hidden="true"></i>${formatNumber(run.source_record_count)} 篇</span>
                        <span><i class="fa-solid fa-download" aria-hidden="true"></i>${formatNumber(run.source_total_download_count)}</span>
                    </span>
                </button>
            `;
        }).join('');
    }

    function markActiveHistoryItem() {
        nodes.history.querySelectorAll('[data-run-id]').forEach((button) => {
            const isActive = button.dataset.runId === state.selectedRunId;
            button.classList.toggle('is-active', isActive);
            button.setAttribute('aria-current', isActive ? 'true' : 'false');
        });
    }

    async function loadHistory({ openFirst = false } = {}) {
        const requestedId = openFirst ? new URLSearchParams(window.location.search).get('run_id') : null;
        const cachedPage = state.historyCache.get(state.page);
        if (cachedPage && !openFirst) {
            renderHistory(cachedPage.items || [], cachedPage.pagination || null);
            status('');
            return;
        }
        status('正在读取分析历史…');
        nodes.history.innerHTML = '<div class="empty-state"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> 正在读取历史…</div>';
        try {
            const params = new URLSearchParams({ page: String(state.page), per_page: String(PAGE_SIZE) });
            if (openFirst) {
                params.set('include_latest', '1');
                if (requestedId) params.set('latest_run_id', requestedId);
            }
            const data = await requestJson(`${apiRoot()}/codex-pdf-analyses/?${params}`);
            state.historyCache.set(state.page, { items: data.items || [], pagination: data.pagination || null });
            renderHistory(data.items || [], data.pagination || null);
            status('');
            if (openFirst) {
                const latestDetail = data.latest_detail;
                if (latestDetail?.run?.id) {
                    state.detailCache.set(latestDetail.run.id, latestDetail);
                    state.selectedRunId = latestDetail.run.id;
                    renderReport(latestDetail);
                    const url = new URL(window.location.href);
                    url.searchParams.set('run_id', latestDetail.run.id);
                    window.history.replaceState({}, '', url);
                    return;
                }
                const selected = requestedId || state.items[0]?.id;
                if (selected) await loadDetail(selected);
            }
        } catch (error) {
            const msg = error.message || '分析历史读取失败，请检查登录状态或稍后重试。';
            nodes.history.innerHTML = `<div class="empty-state">无法加载批次列表<br><button type="button" class="retry-btn" data-retry-history><i class="fa-solid fa-rotate-right" aria-hidden="true"></i> 重新加载</button></div>`;
            nodes.history.querySelector('[data-retry-history]')?.addEventListener('click', () => loadHistory({ openFirst }));
            status(msg, true);
        }
    }

    function roleLabel(value) {
        return ({
            primary_report: '主报告',
            mechanism_support: '机制补充',
            counterpoint: '反向 / 分歧',
            background: '背景资料',
            data_validation: '数据验证',
        })[value] || value || '证据来源';
    }

    function roleClass(value) {
        return ['primary_report', 'mechanism_support', 'counterpoint', 'background', 'data_validation'].includes(value)
            ? `is-${value}`
            : 'is-default';
    }

    function trackLabel(value) {
        return ({
            china_personal: '中国宏观 × 个人命运',
            global_cross_asset: '全球趋势 × 跨资产',
            company_industry: '公司财报 × 产业链',
            commodities: '大宗商品 × 宏观产业',
        })[value] || value || '选题';
    }

    function trackClass(value) {
        return ['china_personal', 'global_cross_asset', 'company_industry', 'commodities'].includes(value)
            ? `is-${value}`
            : 'is-default';
    }

    function rankingLabel(value) {
        return ({
            single_pdf_top: '单篇下载排行',
            topic_single_pdf: '分领域单篇排行',
            special_topic_pdf: '重点专题 PDF',
            commodity_recent_3d: '近三天商品新上传',
            commodity_today: '当日商品新上传',
            commodity_download_gain: '商品同文件下载增量',
            target_pdf: '标的相关 PDF',
            candidate_source: '候选选题 PDF',
        })[value] || value || 'PDF 排名';
    }

    function statusPill(value) {
        const raw = String(value || '').trim();
        if (!raw) return '<span class="status-dot-pill is-other">未提供</span>';
        const lower = raw.toLowerCase();
        const cls = lower === 'done' ? 'is-done' : lower === 'pending' ? 'is-pending' : 'is-other';
        return `<span class="status-dot-pill ${cls}">${escapeHtml(raw)}</span>`;
    }

    function rankBadge(rank) {
        const num = Number(rank);
        const cls = num === 1 ? 'is-1' : num === 2 ? 'is-2' : num === 3 ? 'is-3' : '';
        return `<span class="rank-badge ${cls}">#${escapeHtml(rank)}</span>`;
    }

    function cleanChapterTitle(title) {
        return String(title || '').replace(/^[①②③④⑤⑥⑦⑧⑨⑩]+\s+/, '').trim() || String(title || '');
    }

    function renderMetrics(run, detail) {
        const totalPdfs = Number(run.source_record_count) || 0;
        const citedPdfs = detail.sources?.length || 0;
        const totalDownloads = Number(run.source_total_download_count) || 0;
        const candidateCount = detail.candidates?.length || 0;
        const citeRate = totalPdfs > 0 ? `${(citedPdfs / totalPdfs * 100).toFixed(1)}%` : '—';
        const avgDownload = totalPdfs > 0 ? formatNumber(totalDownloads / totalPdfs) : '—';
        const hasPrimary = detail.candidates?.some((c) => c.is_primary);

        const metrics = [
            { label: '输入 PDF 条目', value: formatNumber(totalPdfs), sub: '本批分析全量清单', icon: 'fa-file-pdf', tone: 'is-indigo' },
            { label: '精选引用 PDF', value: formatNumber(citedPdfs), sub: `入围占比 ${citeRate}`, icon: 'fa-bookmark', tone: 'is-blue' },
            { label: '累计下载次数', value: formatNumber(totalDownloads), sub: `篇均 ${avgDownload} 次`, icon: 'fa-download', tone: 'is-teal' },
            { label: '四轨选题候选', value: formatNumber(candidateCount), sub: hasPrimary ? '含 1 项本期主推' : '结构化选题池', icon: 'fa-compass', tone: 'is-amber' },
        ];

        return `<div class="metric-grid">${metrics.map((m) => `
            <div class="metric-card ${m.tone}">
                <div class="metric-top">
                    <span class="metric-label">${escapeHtml(m.label)}</span>
                    <span class="metric-icon" aria-hidden="true"><i class="fa-solid ${m.icon}"></i></span>
                </div>
                <strong>${escapeHtml(m.value)}</strong>
                <span class="metric-sub">${escapeHtml(m.sub)}</span>
            </div>
        `).join('')}</div>`;
    }

    function disclosure(title, body, { note = '', count = '', index = '', nested = false, open = false, badge = '' } = {}) {
        return `<details class="report-disclosure${nested ? ' is-nested' : ''}"${open ? ' open' : ''}><summary>
            <span class="disclosure-head-left">
                ${index ? `<span class="chapter-index">${escapeHtml(index)}</span>` : ''}
                <span class="disclosure-label">
                    <span class="disclosure-title-row">
                        <strong>${escapeHtml(title)}</strong>
                        ${badge ? `<span class="meta-pill">${escapeHtml(badge)}</span>` : ''}
                    </span>
                    ${note ? `<small>${escapeHtml(note)}</small>` : ''}
                </span>
            </span>
            <span class="disclosure-head-right">
                ${count ? `<span class="count-pill">${escapeHtml(count)}</span>` : ''}
                <i class="fa-solid fa-chevron-down disclosure-chevron" aria-hidden="true"></i>
            </span>
        </summary><div class="disclosure-content">${body}</div></details>`;
    }

    const sectionNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 12 });
    const pdfColumns = ['PDF 文件名', '机构', '报告日候选', '上传时间', '下载', '状态'];
    const pdfCells = (source) => [
        source?.name,
        source?.institution,
        source?.report_date_text,
        source?.upload_time_text,
        source?.download_count,
        source?.status,
    ];

    function sectionTable(title, columns, rows) {
        const statusCol = columns.indexOf('状态');
        return `<div class="table-wrap section-table" tabindex="0" aria-label="${escapeHtml(title)}"><table class="report-table">
            <thead><tr>${columns.map((cell) => `<th scope="col"${cell === 'PDF 文件名' ? ' class="pdf-column"' : ''}>${escapeHtml(cell)}</th>`).join('')}</tr></thead>
            <tbody>${rows.map((row) => `<tr>${row.map((cell, idx) => {
                if (typeof cell === 'number') return `<td class="num">${escapeHtml(sectionNumber.format(cell))}</td>`;
                if (idx === statusCol) return `<td class="nowrap">${statusPill(cell)}</td>`;
                return `<td>${escapeHtml(cell ?? '—')}</td>`;
            }).join('')}</tr>`).join('')}</tbody>
        </table></div>`;
    }

    function sourceTable(title, entries) {
        return sectionTable(title, [...pdfColumns, '用途', '证据说明'], entries.map((link) =>
            [...pdfCells(link.source), roleLabel(link.source_role), link.evidence_note]));
    }

    function renderBlocks(blocks, rankings) {
        const html = [];
        let cards = [];
        let cardKind = '';
        function flush() {
            if (cards.length) html.push(`<div class="section-card-grid ${cardKind}">${cards.join('')}</div>`);
            cards = [];
        }
        for (const block of blocks) {
            const title = escapeHtml(block.title);
            if (['metric', 'finding', 'limitation'].includes(block.kind)) {
                if (cardKind !== block.kind) flush();
                cardKind = block.kind;
                if (block.kind === 'metric') {
                    cards.push(`<div class="metric-card is-blue">
                        <span class="metric-label">${title}</span>
                        <strong>${formatNumber(block.value)}${block.unit ? `<small>${escapeHtml(block.unit)}</small>` : ''}</strong>
                    </div>`);
                } else {
                    const icon = block.kind === 'limitation' ? 'fa-triangle-exclamation' : 'fa-circle-dot';
                    cards.push(`<article class="section-point"><h4><i class="fa-solid ${icon}" aria-hidden="true"></i>${title}</h4><p>${escapeHtml(block.text)}</p></article>`);
                }
                continue;
            }
            flush();
            if (block.kind === 'heading') html.push(`<h4 class="section-subtitle">${title}</h4>`);
            if (block.kind === 'table') {
                const table = sectionTable(block.title, block.columns, block.rows);
                html.push(block.columns.includes('PDF 文件名') || block.rows.length > 6
                    ? disclosure(block.title, table, { count: String(block.rows.length), nested: true })
                    : `<div class="section-table-block"><h4 class="section-subtitle">${title}</h4>${table}</div>`);
            }
            if (block.kind === 'ranking') {
                const rows = rankings.filter((row) => row.ranking_type === block.ranking_type);
                const groups = new Map();
                rows.forEach((row) => {
                    const topic = row.topic_name || '';
                    if (!groups.has(topic)) groups.set(topic, []);
                    groups.get(topic).push(row);
                });
                html.push(disclosure(block.title, [...groups].map(([topic, items]) =>
                    `${topic ? `<h4 class="section-subtitle">${escapeHtml(topic)}</h4>` : ''}
                    ${sectionTable(topic || block.title, ['排名', ...pdfColumns],
                        items.map(({ rank, source }) => [rank, ...pdfCells(source)]))}`).join(''), { count: String(rows.length), nested: true }));
            }
        }
        flush();
        return html.join('');
    }

    function renderSections(sections, rankings = []) {
        if (!sections?.length) return '';
        const listHtml = sections.map((section, idx) => {
            const indexLabel = String(section.ordinal || idx + 1).padStart(2, '0');
            const citeCount = section.sources?.length || 0;
            return disclosure(cleanChapterTitle(section.title), `
                <div class="structured-section">${section.blocks?.length
                    ? renderBlocks(section.blocks, rankings)
                    : `<p class="section-prose">${escapeHtml(section.body_text)}</p>`}
                ${citeCount ? disclosure('本节引用与取材明细', sourceTable('引用与取材', section.sources),
                    { count: `${citeCount} 份`, nested: true }) : ''}</div>
            `, {
                note: section.summary_text || '',
                count: citeCount ? `${citeCount} 引用` : '',
                index: indexLabel,
                open: idx === 0,
                badge: section.evidence_state || '',
            });
        }).join('');

        return `
            <div class="panel-toolbar">
                <span class="panel-toolbar-meta">共 ${sections.length} 个结构化分析章节，支持同时展开对照阅读</span>
                <div class="toolbar-actions">
                    <button type="button" class="ghost-btn" data-chapters-expand><i class="fa-solid fa-angles-down" aria-hidden="true"></i> 全部展开</button>
                    <button type="button" class="ghost-btn" data-chapters-collapse><i class="fa-solid fa-angles-up" aria-hidden="true"></i> 全部收起</button>
                </div>
            </div>
            <div class="chapter-list">${listHtml}</div>
        `;
    }

    function renderKeywordChips(text) {
        if (!text) return '<span class="muted">—</span>';
        const tokens = String(text).split('|').map((item) => item.trim()).filter(Boolean);
        if (!tokens.length) return '<span class="muted">—</span>';
        const limit = 5;
        const visible = tokens.slice(0, limit).map((t) => `<span class="kw-chip">${escapeHtml(t)}</span>`).join('');
        if (tokens.length <= limit) {
            return `<div class="keyword-chips">${visible}</div>`;
        }
        const hidden = tokens.slice(limit).map((t) => `<span class="kw-chip" data-kw-extra hidden>${escapeHtml(t)}</span>`).join('');
        return `<div class="keyword-chips">${visible}${hidden}<button type="button" class="kw-more-btn" data-kw-toggle>+${tokens.length - limit} 更多</button></div>`;
    }

    function renderTopicsTable(topics) {
        const maxDownloads = Math.max(1, ...topics.map((t) => Number(t.total_download_count) || 0));
        const rows = topics.map((topic) => {
            const scopeClass = topic.classification_scope === 'multi' ? 'is-multi' : 'is-primary';
            const scopeText = topic.classification_scope === 'multi' ? '多标签' : '唯一主主题';
            const pct = Math.min(100, Math.max(4, (Number(topic.total_download_count) || 0) / maxDownloads * 100));
            return `
                <tr data-scope="${escapeHtml(topic.classification_scope)}">
                    <td class="nowrap">${rankBadge(topic.rank)}</td>
                    <td class="nowrap"><strong>${escapeHtml(topic.topic_name)}</strong></td>
                    <td class="nowrap"><span class="scope-pill ${scopeClass}">${scopeText}</span></td>
                    <td class="num">${formatNumber(topic.pdf_count)}</td>
                    <td class="num">
                        <div class="cell-bar-wrap">
                            <strong>${formatNumber(topic.total_download_count)}</strong>
                            <span class="cell-bar-track" aria-hidden="true"><span style="width:${pct}%"></span></span>
                        </div>
                    </td>
                    <td class="num">${formatNumber(topic.average_download_count)}</td>
                    <td class="num">${formatNumber(topic.institution_count)}</td>
                    <td>${renderKeywordChips(topic.keywords_text)}</td>
                </tr>
            `;
        }).join('');
        return `<div class="table-wrap"><table class="report-table"><thead><tr>
            <th>排名</th><th>主题</th><th>口径</th><th class="num">PDF 数</th><th class="num">累计下载</th><th class="num">篇均下载</th><th class="num">机构数</th><th>命中关键词</th>
        </tr></thead><tbody>${rows}</tbody></table></div>`;
    }

    function renderTopics(topics) {
        if (!topics?.length) return '';
        const scopes = new Set(topics.map((t) => t.classification_scope));
        const hasBoth = scopes.has('multi') && scopes.has('primary');
        return `
            <section class="content-section" data-topics-section>
                <div class="section-header-row">
                    <h3><i class="fa-solid fa-chart-column" aria-hidden="true"></i>主题热度统计</h3>
                    ${hasBoth ? `<div class="filter-pills" role="group" aria-label="统计口径筛选">
                        <button type="button" class="filter-pill is-active" data-scope-filter="all">全部 (${topics.length})</button>
                        <button type="button" class="filter-pill" data-scope-filter="multi">多标签</button>
                        <button type="button" class="filter-pill" data-scope-filter="primary">唯一主主题</button>
                    </div>` : ''}
                </div>
                ${renderTopicsTable(topics)}
            </section>
        `;
    }

    function renderTargets(targets) {
        if (!targets?.length) return '';
        const maxDownloads = Math.max(1, ...targets.map((t) => Number(t.total_download_count) || 0));
        return `
            <section class="content-section">
                <div class="section-header-row">
                    <h3><i class="fa-solid fa-arrow-trend-up" aria-hidden="true"></i>重点标的聚合</h3>
                    <span class="count-pill">${targets.length} 个标的</span>
                </div>
                <div class="table-wrap"><table class="report-table"><thead><tr>
                    <th>代码</th><th>标的</th><th>主主题</th><th class="num">PDF 数</th><th class="num">累计下载</th><th class="num">篇均下载</th><th>覆盖机构</th><th>聚合说明</th>
                </tr></thead><tbody>${targets.map((row) => {
                    const pct = Math.min(100, Math.max(4, (Number(row.total_download_count) || 0) / maxDownloads * 100));
                    return `<tr>
                        <td class="nowrap"><span class="ticker-pill">${escapeHtml(row.ticker)}</span></td>
                        <td class="nowrap"><strong>${escapeHtml(row.display_name)}</strong></td>
                        <td class="nowrap">${escapeHtml(row.main_topic || '—')}</td>
                        <td class="num">${formatNumber(row.pdf_count)}</td>
                        <td class="num">
                            <div class="cell-bar-wrap">
                                <strong>${formatNumber(row.total_download_count)}</strong>
                                <span class="cell-bar-track" aria-hidden="true"><span style="width:${pct}%"></span></span>
                            </div>
                        </td>
                        <td class="num">${formatNumber(row.average_download_count)}</td>
                        <td>${escapeHtml(row.institutions_text || '—')}</td>
                        <td>${escapeHtml(row.aggregation_note || '—')}</td>
                    </tr>`;
                }).join('')}</tbody></table></div>
            </section>
        `;
    }

    function renderPdfItem(source, { rank = null, role = '', reason = '' } = {}) {
        const hasInst = Boolean(source?.institution);
        const title = source?.name || '';
        return `
            <article class="evidence-card">
                <div class="evidence-left">
                    ${rank !== null
                        ? rankBadge(rank)
                        : '<span class="pdf-icon-badge" aria-hidden="true"><i class="fa-regular fa-file-pdf"></i></span>'}
                    <div class="evidence-body">
                        <div class="evidence-title-row">
                            ${role ? `<span class="role-chip ${roleClass(role)}">${escapeHtml(roleLabel(role))}</span>` : ''}
                            <span class="evidence-title">${escapeHtml(title)}</span>
                        </div>
                        ${reason ? `<p class="evidence-reason">${escapeHtml(reason)}</p>` : ''}
                        <div class="source-meta">
                            <span class="meta-pill ${hasInst ? 'is-inst' : 'is-unknown'}">
                                <i class="fa-solid fa-building-columns" aria-hidden="true"></i>
                                ${escapeHtml(source?.institution || '机构未提供')}
                            </span>
                            <span>报告日 ${escapeHtml(source?.report_date_text || '未提供')}</span>
                            <span>上传 ${escapeHtml(source?.upload_time_text || '未提供')}</span>
                            ${statusPill(source?.status)}
                        </div>
                    </div>
                </div>
                <div class="evidence-right">
                    <span class="dl-badge" title="累计下载次数"><i class="fa-solid fa-download" aria-hidden="true"></i>${formatNumber(source?.download_count)}</span>
                    <button type="button" class="copy-icon-btn" data-copy-text="${escapeHtml(title)}" aria-label="复制文件名">
                        <i class="fa-regular fa-copy" aria-hidden="true"></i> 复制标题
                    </button>
                </div>
            </article>
        `;
    }

    function renderRankings(rankings) {
        if (!rankings?.length) return '';
        const groups = new Map();
        rankings.forEach((row) => {
            const key = `${row.ranking_type}|||${row.topic_name || ''}`;
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(row);
        });
        const entries = [...groups.entries()];
        return `
            <section class="content-section">
                <div class="section-header-row">
                    <h3><i class="fa-solid fa-ranking-star" aria-hidden="true"></i>PDF 排行与专题清单</h3>
                    <span class="panel-toolbar-meta">${entries.length} 组榜单</span>
                </div>
                ${entries.map(([key, rows], idx) => {
                    const [type, topic] = key.split('|||');
                    return disclosure(
                        [rankingLabel(type), topic].filter(Boolean).join(' · '),
                        `<div class="evidence-list">${rows.map((row) => renderPdfItem(row.source, { rank: row.rank })).join('')}</div>`,
                        { count: `${rows.length} 篇`, open: idx === 0 },
                    );
                }).join('')}
            </section>
        `;
    }

    function renderCandidates(candidates) {
        if (!candidates?.length) return '';
        // Sort so primary flagship candidate appears first (full-width), followed by others in ordinal order
        const ordered = [...candidates].sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || (a.ordinal || 0) - (b.ordinal || 0));
        const tracks = [...new Set(ordered.map((c) => c.track_code).filter(Boolean))];

        return `
            <section class="content-section" data-candidates-section>
                <div class="section-header-row">
                    <h3><i class="fa-solid fa-lightbulb" aria-hidden="true"></i>四轨选题候选池</h3>
                    ${tracks.length > 1 ? `<div class="filter-pills" role="group" aria-label="按轨道筛选">
                        <button type="button" class="filter-pill is-active" data-track-filter="all">全部 (${ordered.length})</button>
                        ${tracks.map((code) => `<button type="button" class="filter-pill" data-track-filter="${escapeHtml(code)}">${escapeHtml(trackLabel(code).split(' × ')[0])}</button>`).join('')}
                    </div>` : ''}
                </div>
                <div class="candidate-grid">${ordered.map((candidate) => `
                    <article class="candidate-card ${candidate.is_primary ? 'is-primary' : ''}" data-track="${escapeHtml(candidate.track_code)}" data-candidate-key="${escapeHtml(candidate.candidate_key || '')}">
                        <div class="candidate-header">
                            <div class="candidate-badges">
                                ${candidate.is_primary ? '<span class="primary-badge"><i class="fa-solid fa-star" aria-hidden="true"></i> 本期主推</span>' : ''}
                                <span class="track-badge ${trackClass(candidate.track_code)}">${escapeHtml(trackLabel(candidate.track_code))}</span>
                                <span class="priority-badge">P${escapeHtml(candidate.priority)}</span>
                            </div>
                            <h4>${escapeHtml(candidate.title)}</h4>
                        </div>
                        <div class="candidate-question">
                            <span>核心母问题</span>
                            ${escapeHtml(candidate.parent_question)}
                        </div>
                        <div class="candidate-details-grid">
                            <div class="candidate-field">
                                <div class="candidate-field-label"><i class="fa-solid fa-bullseye" aria-hidden="true"></i> 推荐理由</div>
                                <p>${escapeHtml(candidate.rationale)}</p>
                            </div>
                            ${candidate.audience ? `<div class="candidate-field">
                                <div class="candidate-field-label"><i class="fa-solid fa-users" aria-hidden="true"></i> 目标受众</div>
                                <p>${escapeHtml(candidate.audience)}</p>
                            </div>` : ''}
                            ${candidate.new_evidence ? `<div class="candidate-field">
                                <div class="candidate-field-label"><i class="fa-solid fa-circle-plus" aria-hidden="true"></i> 本期新增证据</div>
                                <p>${escapeHtml(candidate.new_evidence)}</p>
                            </div>` : ''}
                            ${candidate.uncertainty_text ? `<div class="candidate-uncertainty">
                                <div class="candidate-field-label"><i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i> 不确定性与核查提示</div>
                                <p>${escapeHtml(candidate.uncertainty_text)}</p>
                            </div>` : ''}
                        </div>
                        ${candidate.sources?.length ? disclosure(
                            '查看支撑研报与入选理由',
                            `<div class="candidate-source-list">${candidate.sources.map((link) => renderPdfItem(link.source, {
                                role: link.source_role,
                                reason: link.selection_reason,
                            })).join('')}</div>`,
                            { count: `${candidate.sources.length} 份引用`, nested: true },
                        ) : ''}
                    </article>
                `).join('')}</div>
            </section>
        `;
    }

    function renderSourceIndex(sources) {
        if (!sources?.length) return '';
        return `<div class="evidence-list">${sources.map((source) => renderPdfItem(source)).join('')}</div>`;
    }

    function renderThemeBars(themes, mode = 'downloads') {
        const sorted = [...themes].sort((a, b) => mode === 'count'
            ? (b.pdf_count - a.pdf_count) || (b.total_download_count - a.total_download_count)
            : (b.total_download_count - a.total_download_count) || (b.pdf_count - a.pdf_count)
        ).slice(0, 6);
        const maxVal = Math.max(1, ...sorted.map((t) => mode === 'count' ? t.pdf_count : t.total_download_count));
        return sorted.map((theme, idx) => {
            const primaryVal = mode === 'count' ? theme.pdf_count : theme.total_download_count;
            const width = Math.min(100, Math.max(4, primaryVal / maxVal * 100));
            const statHtml = mode === 'count'
                ? `${formatNumber(theme.pdf_count)} 篇<small>· ${formatNumber(theme.total_download_count)} 下载</small>`
                : `${formatNumber(theme.total_download_count)}<small>· ${formatNumber(theme.pdf_count)} 篇</small>`;
            return `<div class="theme-row">
                <span class="theme-rank ${idx < 3 ? 'is-top' : ''}">${idx + 1}</span>
                <span class="theme-name" title="${escapeHtml(theme.topic_name)}">${escapeHtml(theme.topic_name)}</span>
                <span class="theme-stat">${statHtml}</span>
                <span class="theme-track" aria-hidden="true"><span style="width:${width}%"></span></span>
            </div>`;
        }).join('');
    }

    function renderOverview(detail, run) {
        const primary = detail.candidates?.find((candidate) => candidate.is_primary);
        const multiThemes = (detail.topics || []).filter((topic) => topic.classification_scope === 'multi');
        const allThemes = multiThemes.length ? multiThemes : (detail.topics || []);
        const candidates = [...(detail.candidates || [])].sort((a, b) => Number(b.is_primary) - Number(a.is_primary) || (a.ordinal || 0) - (b.ordinal || 0));

        return `
            ${primary ? `<article class="lead-card">
                <div class="lead-top">
                    <span class="lead-kicker"><i class="fa-solid fa-star" aria-hidden="true"></i> 本期主推选题</span>
                    <span class="lead-track-pill">${escapeHtml(trackLabel(primary.track_code))}</span>
                    <span class="lead-track-pill">优先级 P${escapeHtml(primary.priority)}</span>
                </div>
                <h3>${escapeHtml(primary.title)}</h3>
                ${primary.parent_question ? `<div class="lead-question"><strong>母问题：</strong>${escapeHtml(primary.parent_question)}</div>` : ''}
                <p class="lead-rationale">${escapeHtml(primary.rationale)}</p>
                <div class="lead-actions">
                    <button type="button" class="archive-action" data-show-tab="candidates">查看四轨选题与证据 <i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button>
                    <button type="button" class="archive-action is-secondary" data-show-tab="sections">阅读分析正文</button>
                    ${primary.sources?.length ? `<span class="lead-cite-note"><i class="fa-regular fa-file-pdf" aria-hidden="true"></i> 直接支撑研报 ${primary.sources.length} 份</span>` : ''}
                </div>
            </article>` : ''}
            <div class="overview-grid">
                <div class="overview-stack">
                    <section class="overview-card">
                        <div class="overview-card-head">
                            <h3><i class="fa-solid fa-align-left" aria-hidden="true"></i>核心摘要</h3>
                        </div>
                        <p class="overview-summary-box">${escapeHtml(run.overall_summary || '暂无摘要')}</p>
                    </section>
                    ${candidates.length ? `<section class="overview-card">
                        <div class="overview-card-head">
                            <h3><i class="fa-solid fa-compass" aria-hidden="true"></i>四轨候选速览</h3>
                            <span class="count-pill">${candidates.length}</span>
                        </div>
                        <div class="quick-candidate-list">
                            ${candidates.map((c) => `
                                <button type="button" class="quick-candidate-btn" data-jump-candidate="${escapeHtml(c.candidate_key || '')}">
                                    <span class="quick-candidate-main">
                                        <span class="quick-candidate-title">${escapeHtml(c.title)}</span>
                                        <span class="quick-candidate-sub">
                                            <span class="track-badge ${trackClass(c.track_code)}">${escapeHtml(trackLabel(c.track_code).split(' × ')[0])}</span>
                                            ${c.is_primary ? '<span class="meta-pill is-inst">主推</span>' : `<span class="meta-pill">P${escapeHtml(c.priority)}</span>`}
                                            ${c.sources?.length ? `<span class="muted" style="font-size:11.5px">${c.sources.length} 份引用</span>` : ''}
                                        </span>
                                    </span>
                                    <i class="fa-solid fa-chevron-right quick-candidate-arrow" aria-hidden="true"></i>
                                </button>
                            `).join('')}
                        </div>
                    </section>` : ''}
                </div>
                ${allThemes.length ? `<section class="overview-card" data-theme-card>
                    <div class="overview-card-head">
                        <h3><i class="fa-solid fa-fire" aria-hidden="true"></i>主要研究主题</h3>
                        <div class="mini-toggle" role="group" aria-label="排序维度">
                            <button type="button" class="is-active" data-theme-mode="downloads">按下载</button>
                            <button type="button" data-theme-mode="count">按篇数</button>
                        </div>
                    </div>
                    <p class="chart-caption">${multiThemes.length ? '标题多标签交叉统计 · Top 6' : '主题统计 · Top 6'}</p>
                    <div class="theme-list" data-theme-list>${renderThemeBars(allThemes, 'downloads')}</div>
                    <div class="overview-card-foot">
                        <button type="button" class="text-link-btn" data-show-tab="data">查看全部 ${allThemes.length} 个主题与榜单 <i class="fa-solid fa-arrow-right" aria-hidden="true"></i></button>
                    </div>
                </section>` : ''}
            </div>
        `;
    }

    function initSourceSearch(panel, sources) {
        const input = panel.querySelector('input[type="search"]');
        const sortSelect = panel.querySelector('[data-source-sort]');
        const statusButtons = [...panel.querySelectorAll('[data-status-filter]')];
        const list = panel.querySelector('.source-results');
        const info = panel.querySelector('.source-count');
        const prev = panel.querySelector('[data-source-prev]');
        const next = panel.querySelector('[data-source-next]');
        const pageSize = 10;
        let page = 0;
        let statusFilter = 'all';

        function update() {
            const query = input.value.trim().toLowerCase();
            const sortBy = sortSelect?.value || 'downloads';
            let matches = sources.filter((source) => {
                if (statusFilter !== 'all' && String(source.status || '').toLowerCase() !== statusFilter) return false;
                if (!query) return true;
                return [source.name, source.institution, source.report_date_text].some((value) =>
                    String(value || '').toLowerCase().includes(query));
            });

            if (sortBy === 'downloads') {
                matches = [...matches].sort((a, b) => (Number(b.download_count) || 0) - (Number(a.download_count) || 0));
            } else if (sortBy === 'upload') {
                matches = [...matches].sort((a, b) => String(b.upload_time_text || '').localeCompare(String(a.upload_time_text || '')));
            }

            const start = page * pageSize;
            list.innerHTML = matches.length ? renderSourceIndex(matches.slice(start, start + pageSize))
                : '<p class="empty-state">没有匹配的引用研报</p>';
            info.textContent = matches.length ? `${start + 1}–${Math.min(start + pageSize, matches.length)} / ${matches.length} 份` : '0 份';
            prev.disabled = page === 0;
            next.disabled = start + pageSize >= matches.length;
        }

        input.addEventListener('input', () => { page = 0; update(); });
        sortSelect?.addEventListener('change', () => { page = 0; update(); });
        statusButtons.forEach((btn) => {
            btn.addEventListener('click', () => {
                statusFilter = btn.dataset.statusFilter;
                statusButtons.forEach((b) => b.classList.toggle('is-active', b === btn));
                page = 0;
                update();
            });
        });
        prev.addEventListener('click', () => { if (!prev.disabled) { page--; update(); } });
        next.addEventListener('click', () => { if (!next.disabled) { page++; update(); } });
        update();
    }

    function bindInteractivePanels(panel, key, detail, selectTabByKey) {
        if (key === 'overview') {
            panel.querySelectorAll('[data-show-tab]').forEach((btn) => {
                btn.addEventListener('click', () => selectTabByKey(btn.dataset.showTab, true));
            });
            panel.querySelectorAll('[data-jump-candidate]').forEach((btn) => {
                btn.addEventListener('click', () => {
                    const targetKey = btn.dataset.jumpCandidate;
                    selectTabByKey('candidates', false);
                    const card = nodes.content.querySelector(`[data-candidate-key="${CSS.escape(targetKey)}"]`);
                    if (card) {
                        card.scrollIntoView({ behavior: 'smooth', block: 'center' });
                        card.classList.add('is-highlighted');
                        window.setTimeout(() => card.classList.remove('is-highlighted'), 1600);
                    }
                });
            });
            const multiThemes = (detail.topics || []).filter((t) => t.classification_scope === 'multi');
            const allThemes = multiThemes.length ? multiThemes : (detail.topics || []);
            const themeList = panel.querySelector('[data-theme-list]');
            const toggleBtns = [...panel.querySelectorAll('[data-theme-mode]')];
            toggleBtns.forEach((btn) => {
                btn.addEventListener('click', () => {
                    toggleBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
                    if (themeList) themeList.innerHTML = renderThemeBars(allThemes, btn.dataset.themeMode);
                });
            });
        }

        if (key === 'sections') {
            const getChapters = () => [...panel.querySelectorAll('.chapter-list > .report-disclosure')];
            panel.querySelector('[data-chapters-expand]')?.addEventListener('click', () => {
                getChapters().forEach((el) => { el.open = true; });
            });
            panel.querySelector('[data-chapters-collapse]')?.addEventListener('click', () => {
                getChapters().forEach((el) => { el.open = false; });
            });
        }

        if (key === 'data') {
            const scopeBtns = [...panel.querySelectorAll('[data-scope-filter]')];
            const topicRows = [...panel.querySelectorAll('[data-topics-section] tbody tr')];
            scopeBtns.forEach((btn) => {
                btn.addEventListener('click', () => {
                    const scope = btn.dataset.scopeFilter;
                    scopeBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
                    topicRows.forEach((row) => {
                        row.hidden = scope !== 'all' && row.dataset.scope !== scope;
                    });
                });
            });
            panel.addEventListener('click', (event) => {
                const kwToggle = event.target.closest('[data-kw-toggle]');
                if (!kwToggle) return;
                const container = kwToggle.closest('.keyword-chips');
                const extras = [...container.querySelectorAll('[data-kw-extra]')];
                const isExpanded = kwToggle.dataset.expanded === '1';
                extras.forEach((chip) => { chip.hidden = isExpanded; });
                kwToggle.dataset.expanded = isExpanded ? '0' : '1';
                kwToggle.textContent = isExpanded ? `+${extras.length} 更多` : '收起';
            });
        }

        if (key === 'candidates') {
            const filterBtns = [...panel.querySelectorAll('[data-track-filter]')];
            const cards = [...panel.querySelectorAll('.candidate-card')];
            filterBtns.forEach((btn) => {
                btn.addEventListener('click', () => {
                    const track = btn.dataset.trackFilter;
                    filterBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
                    cards.forEach((card) => {
                        card.hidden = track !== 'all' && card.dataset.track !== track;
                    });
                });
            });
        }

        if (key === 'sources') {
            initSourceSearch(panel, detail.sources || []);
        }
    }

    function renderReport(detail) {
        const run = detail.run || {};
        const title = run.source_filename || 'PDF 分析报告';
        const sources = detail.sources || [];
        const shaFull = run.source_sha256 || run.source_sha256_prefix || '';
        const shaShort = shaFull.length > 16 ? `${shaFull.slice(0, 12)}…${shaFull.slice(-6)}` : (shaFull || '—');

        const tabs = [
            ['overview', '概览', 'fa-compass', '', () => renderOverview(detail, run)],
            ['sections', '分析正文', 'fa-book-open', detail.sections?.length ? String(detail.sections.length) : '', () => renderSections(detail.sections, detail.rankings)],
            ['data', '统计与排行', 'fa-chart-column', '', () => `
                ${renderTopics(detail.topics)}
                ${renderTargets(detail.targets)}
                ${renderRankings(detail.rankings)}`],
            ['candidates', '选题池', 'fa-lightbulb', detail.candidates?.length ? String(detail.candidates.length) : '', () => renderCandidates(detail.candidates)],
            ['sources', '引用 PDF', 'fa-file-pdf', sources.length ? String(sources.length) : '', () => {
                const doneCount = sources.filter((s) => String(s.status || '').toLowerCase() === 'done').length;
                const pendingCount = sources.filter((s) => String(s.status || '').toLowerCase() === 'pending').length;
                return `
                    <div class="source-toolbar">
                        <div class="search-box">
                            <i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i>
                            <input type="search" aria-label="搜索引用 PDF" placeholder="按文件名、机构或日期关键词搜索…">
                        </div>
                        <div class="source-toolbar-right">
                            ${doneCount && pendingCount ? `<div class="filter-pills" role="group" aria-label="按状态筛选">
                                <button type="button" class="filter-pill is-active" data-status-filter="all">全部</button>
                                <button type="button" class="filter-pill" data-status-filter="done">done (${doneCount})</button>
                                <button type="button" class="filter-pill" data-status-filter="pending">pending (${pendingCount})</button>
                            </div>` : ''}
                            <select class="source-select" data-source-sort aria-label="排序方式">
                                <option value="downloads">按下载降序</option>
                                <option value="upload">按上传时间</option>
                                <option value="default">默认顺序</option>
                            </select>
                            <div class="source-controls">
                                <button type="button" data-source-prev aria-label="上一页"><i class="fa-solid fa-chevron-left" aria-hidden="true"></i></button>
                                <span class="source-count" role="status"></span>
                                <button type="button" data-source-next aria-label="下一页"><i class="fa-solid fa-chevron-right" aria-hidden="true"></i></button>
                            </div>
                        </div>
                    </div>
                    <div class="source-results"></div>
                `;
            }],
        ];

        nodes.empty.hidden = true;
        nodes.content.hidden = false;
        nodes.content.innerHTML = `
            <header class="report-head">
                <div class="report-head-bar">
                    <div class="report-head-meta">
                        <span class="batch-pill"><i class="fa-regular fa-clock" aria-hidden="true"></i> 分析于 ${escapeHtml(formatDate(run.completed_at || run.created_at))}</span>
                        ${run.analysis_version ? `<span class="batch-pill is-version">${escapeHtml(run.analysis_version)}</span>` : ''}
                        ${run.contract_version ? `<span class="batch-pill">${escapeHtml(run.contract_version)}</span>` : ''}
                    </div>
                </div>
                <h2><i class="fa-regular fa-file-code" aria-hidden="true"></i>${escapeHtml(title)}</h2>
                ${renderMetrics(run, detail)}
                <details class="provenance-disclosure">
                    <summary>
                        <i class="fa-solid fa-shield-halved" aria-hidden="true"></i>
                        <span>来源校验与数据质量说明</span>
                        <i class="fa-solid fa-chevron-down chevron" aria-hidden="true"></i>
                    </summary>
                    <div class="provenance-body">
                        <div class="report-tags">
                            <span class="report-tag"><i class="fa-regular fa-calendar" aria-hidden="true"></i> 源清单导出 ${escapeHtml(formatDate(run.source_exported_at))}</span>
                            ${run.contract_version ? `<span class="report-tag is-mono">${escapeHtml(run.contract_version)}</span>` : ''}
                            ${run.analysis_version ? `<span class="report-tag is-mono">${escapeHtml(run.analysis_version)}</span>` : ''}
                            ${shaFull ? `<button type="button" class="copy-chip-btn" data-copy-text="${escapeHtml(shaFull)}" title="点击复制完整 SHA-256：${escapeHtml(shaFull)}">
                                <i class="fa-solid fa-fingerprint" aria-hidden="true"></i> SHA-256 ${escapeHtml(shaShort)}
                            </button>` : ''}
                        </div>
                        ${run.data_quality_note ? `<div class="quality-note">
                            <div class="quality-note-title"><i class="fa-solid fa-circle-info" aria-hidden="true"></i> 数据质量与口径检查</div>
                            <div>${escapeHtml(run.data_quality_note)}</div>
                        </div>` : ''}
                    </div>
                </details>
            </header>
            <div class="report-tabs" role="tablist" aria-label="报告视图">
                ${tabs.map(([key, label, icon, badge]) => `<button type="button" role="tab" id="tab-${key}"
                    aria-controls="panel-${key}" aria-selected="false" tabindex="-1">
                    <i class="fa-solid ${icon}" aria-hidden="true"></i>
                    <span>${label}</span>
                    ${badge ? `<span class="tab-badge">${escapeHtml(badge)}</span>` : ''}
                </button>`).join('')}
            </div>
            ${tabs.map(([key]) => `<div class="tab-panel" role="tabpanel" id="panel-${key}" aria-labelledby="tab-${key}" tabindex="0" hidden></div>`).join('')}
        `;

        const buttons = [...nodes.content.querySelectorAll('[role="tab"]')];
        const panels = [...nodes.content.querySelectorAll('[role="tabpanel"]')];
        const loaded = new Set();

        function select(index, focus = false) {
            const [key, , , , render] = tabs[index];
            const panel = panels[index];
            if (!loaded.has(key)) {
                panel.innerHTML = render() || '<p class="empty-state">本批次暂无此项内容</p>';
                bindInteractivePanels(panel, key, detail, selectTabByKey);
                loaded.add(key);
            }
            buttons.forEach((button, i) => {
                button.setAttribute('aria-selected', String(i === index));
                button.tabIndex = i === index ? 0 : -1;
                panels[i].hidden = i !== index;
            });
            if (focus) buttons[index].focus();
        }

        function selectTabByKey(targetKey, focus = false) {
            const idx = tabs.findIndex(([k]) => k === targetKey);
            if (idx >= 0) select(idx, focus);
        }

        buttons.forEach((button, index) => {
            button.addEventListener('click', () => select(index));
            button.addEventListener('keydown', (event) => {
                const destination = {
                    ArrowLeft: (index + tabs.length - 1) % tabs.length,
                    ArrowRight: (index + 1) % tabs.length,
                    Home: 0,
                    End: tabs.length - 1,
                };
                if (!Object.hasOwn(destination, event.key)) return;
                event.preventDefault();
                select(destination[event.key], true);
            });
        });

        select(0);
        markActiveHistoryItem();
        document.title = `${run.selected_candidate_title || title} - Codex PDF 分析归档`;
    }

    async function loadDetail(runId) {
        const serial = ++state.requestSerial;
        state.selectedRunId = runId;
        markActiveHistoryItem();
        const cached = state.detailCache.get(runId);
        if (cached) {
            renderReport(cached);
            status('');
            const url = new URL(window.location.href);
            url.searchParams.set('run_id', runId);
            window.history.replaceState({}, '', url);
            return;
        }
        nodes.empty.hidden = false;
        nodes.content.hidden = true;
        nodes.empty.innerHTML = '<div class="empty-icon"><i class="fa-solid fa-spinner fa-spin"></i></div><h2>正在读取报告</h2><p>正在加载结构化分析结果与 PDF 引用…</p>';
        status('正在打开分析报告…');
        try {
            const detail = await requestJson(`${apiRoot()}/codex-pdf-analyses/${encodeURIComponent(runId)}`);
            if (serial !== state.requestSerial) return;
            state.detailCache.set(runId, detail);
            renderReport(detail);
            status('');
            const url = new URL(window.location.href);
            url.searchParams.set('run_id', runId);
            window.history.replaceState({}, '', url);
        } catch (error) {
            if (serial !== state.requestSerial) return;
            const msg = error.message || '请稍后重试';
            nodes.empty.innerHTML = `<div class="empty-icon"><i class="fa-solid fa-triangle-exclamation"></i></div>
                <h2>报告读取失败</h2>
                <p>${escapeHtml(msg)}</p>
                <button type="button" class="retry-btn" data-retry-detail><i class="fa-solid fa-rotate-right" aria-hidden="true"></i> 重新读取</button>`;
            nodes.empty.querySelector('[data-retry-detail]')?.addEventListener('click', () => loadDetail(runId));
            status(error.message || '分析详情读取失败。', true);
        }
    }

    nodes.content.addEventListener('click', (event) => {
        const copyBtn = event.target.closest('[data-copy-text]');
        if (copyBtn) {
            copyText(copyBtn.dataset.copyText, copyBtn);
        }
    });

    nodes.history.addEventListener('click', (event) => {
        const button = event.target.closest('[data-run-id]');
        if (button) loadDetail(button.dataset.runId);
    });
    nodes.prev.addEventListener('click', async () => {
        if (state.page <= 1) return;
        state.page -= 1;
        await loadHistory();
    });
    nodes.next.addEventListener('click', async () => {
        if (state.page >= state.pages) return;
        state.page += 1;
        await loadHistory();
    });

    loadHistory({ openFirst: true });
})();
