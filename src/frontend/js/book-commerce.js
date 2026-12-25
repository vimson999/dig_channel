(() => {
    'use strict';
    const base = `${(window.API_BASE_URL || window.CONFIG?.API_BASE_URL || '/api/v1').replace(/\/$/, '')}/book-commerce`;
    const state = {
        tab: 'accounts',
        page: 1,
        total: 0,
        size: 20,
        preview: null,
        previewFile: null,
        previewKey: null,
        categoryOptions: [],
        categoryIds: new Set(),
        accountOptions: [],
        accountId: '',
        platform: '',
        isAdmin: false,
        mktTracks: [],
        mktSelectedTrack: '',
        mktAdvancedOpen: true,
        contextData: null,
        trends: {
            chartType: 'delta',
            deltaView: 'stacked',
            metric: 'total_sales',
            scope: 'delta_top10',
            startDate: '2026-12-10',
            endDate: '',
            data: null,
            selectedIds: null,
            fallbackMode: false
        }
    };

    let activeLoadController = null;
    let activeLoadSeq = 0;
    let trendsChartInstance = null;

    const MKT_TRACK_CHOICES = ['养生中医', '国学哲学', '心理认知', '家庭教育', '历史人物', '经管职场AI', '人文生活', 'K12教辅', '综合读物'];
    const $ = id => document.getElementById(id);

    const mktStatusLabel = value => ({inbox: '待筛选', candidate: '拟测品', testing: '测品中', excluded: '已剔除'}[value] || value || '待筛选');
    const decisionLabel = value => ({pending: '待处理', saved: '已收藏', dismissed: '已忽略', to_research: '待研究'}[value] || value || '待处理');
    const platformLabel = value => ({wechat_store: '微信小店', wechat_channels: '微信视频号', douyin: '抖音', xiaohongshu: '小红书'}[value] || value || '—');

    const qualityLabels = {
        exact: '精确值', rounded: '约数', lower_bound: '下限值', unknown: '未标注',
        missing_previous_day: '缺少前一日数据', missing: '缺失', invalid: '数据无效',
        regressed: '累计值回落', no_baseline: '缺少基准数据', different_series: '数据来源发生变化',
        imprecise_metric: '数值精度不足', missing_metric: '指标缺失', counter_decrease: '累计值回落',
        irregular_window: '统计间隔不规则', provisional: '当日暂定'
    };
    const reasonLabels = {
        unknown_scope: '销量口径不明确', insufficient_metrics: '数据不足', no_sales_growth: '销量未增长',
        shares_below_threshold: '转发增长未达到门槛', account_mismatch: '账号不一致', window_mismatch: '统计时间不匹配',
        unverified_link: '商品关联未确认', new_video: '视频发布时间较新', stale_input: '分析已过期'
    };
    const scopeLabels = {account_listing: '账号橱窗', platform_listing: '平台商品', unknown: '未区分'};
    const kindLabels = {account: '账号概况', showcase: '商品动销', video: '视频互动'};
    const sourceLabels = {wechat_channels_screen_benchmark: '视频号页面采集', wechat_channels: '视频号采集'};

    const fieldLabels = {
        account_name: '对标账号', category: '所属赛道', location: '账号地区', bio: '账号简介', is_ai_content: '是否标注 AI 内容',
        business_date: '业务日期', observed_at: '采集时间', received_at: '接收时间', computed_at: '计算时间', start_date: '开始日期', end_date: '结束日期',
        total_posts: '作品总数', showcase_rating: '橱窗评分', buyers_count: '跟买人数', total_sales: '橱窗累计销量', repeat_customers: '回头客数', total_products: '在售商品数',
        cumulative_sales: '累计销量', sales_delta: '销量增长', shares_delta: '转发增长', likes: '累计点赞', delta_likes: '新增点赞', shares: '累计转发', delta_shares: '新增转发', comments: '累计评论', views: '播放量',
        listing_title: '商品名称', video_title: '视频标题', title: '名称', author: '作者', publisher: '出版社', price: '价格',
        metric_scope: '销量口径', kind: '数据类型', source: '数据来源', decision: '当前标记', note: '备注', current_status: '候选状态',
        window_start: '统计开始时间', window_end: '统计结束时间', previous: '上次观测', current: '本次观测', current_values: '当前观测值', deltas: '日度变化', value: '观测值', quality: '数据质量',
        delta: '变化量', eligible: '可用于计算', reason: '数据说明', reason_codes: '入选说明', scope: '销量范围', message: '说明', competing_video_count: '同期其他视频数',
        shares_threshold: '转发增长门槛', source_priority: '数据来源优先级', version: '版本号', status: '处理状态', error_code: '错误代码', created_at: '创建时间', updated_at: '更新时间', signed_delta: '带方向变化量',
        created_observations: '新增观测', duplicate_observations: '重复观测', account_count: '监测账号', listing_count: '橱窗商品', video_count: '对标视频', marketplace_book_count: '选品库图书', latest_observed_date: '最近数据日期',
        spu_id: 'SPU ID', platform: '来源平台', short_name: '商品短标题', shop_name: '店铺名称', price_yuan: '到手价 (元)', selling_price_yuan: '日常售价 (元)',
        commission_rate_pct: '佣金率 (%)', commission_yuan: '单单预估佣金 (元)', monthly_sales: '月销量', total_stock: '库存数',
        shop_score: '店铺评分', shop_score_level_text: '评分档位', good_evaluation_rate_pct: '好评率 (%)', number_of_promoters: '带货达人数',
        has_quality_warning: '官方限流预警', quality_warning_tips: '预警详情', guarantees: '服务保障', performance_labels: '销量标签',
        endorsement_labels: '达人背书', primary_track: '主赛道分类', track_tags: '细分标签', tag_source: '打标方式', is_k12_edu: '是否 K12 教辅',
        selection_status: '选品状态', first_captured_at: '首次采集', last_captured_at: '最近采集', spu_link: '商品链接', source_url: '原始链接'
    };

    const hiddenDetailFields = new Set([
        'id', 'run_id', 'generation_id', 'target_key', 'series_key', 'slot_key', 'batch_id', 'content_hash',
        'selected_observation_id', 'previous_observation_id', 'selected_series', 'calculation_version', 'rule_version',
        'evidence_run_id', 'owner_user_id', 'account_id', 'video_id', 'listing_id', 'account_listing_id',
        'recommendation_id', 'decision_version', 'raw_snapshot', 'head_image', 'shop_app_id', 'shop_score_level',
        'return_rate_raw', 'source_category_ids', 'boost_commission_rate_pct', 'boost_commission_yuan', 'is_non_book'
    ]);

    // Identifier and code fields must never receive thousand-separator formatting.
    const identifierDetailFields = new Set([
        'spu_id', 'shop_app_id', 'external_id', 'source_key', 'isbn13', 'version', 'expected_version'
    ]);

    const tabSubtitles = {
        accounts: '已采集对标账号的最新快照与赛道分布',
        trends: '多账号时间 × 销量全景大图，支持折线趋势、分组柱状与区间净增排行',
        marketplace: '微信小店图书选品池，支持细分类目与佣金筛选',
        products: '按日度有效窗口统计的商品销量增量排行',
        videos: '按日度有效窗口统计的视频转发增量排行',
        candidates: '视频互动与同账号橱窗销量同期增长线索',
        decisions: '个人收藏、待研究与忽略记录（重算后保留）',
        imports: '管理员数据导入、分析重算与规则配置'
    };

    const node = (tag, value, className) => {
        const element = document.createElement(tag);
        if (value != null) element.textContent = String(value);
        if (className) element.className = className;
        return element;
    };

    function safeHttpUrl(value) {
        if (!value || typeof value !== 'string') return null;
        try {
            const parsed = new URL(value, window.location.origin);
            return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : null;
        } catch (_) {
            return null;
        }
    }

    function createExternalLink(url, label, className = '') {
        const safe = safeHttpUrl(url);
        if (!safe) return null;
        const a = document.createElement('a');
        a.href = safe;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        if (className) a.className = className;
        a.textContent = label;
        return a;
    }

    function createSvgIcon(pathD, className = 'btn-icon') {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 20 20');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '1.7');
        svg.setAttribute('aria-hidden', 'true');
        if (className) svg.setAttribute('class', className);
        for (const d of (Array.isArray(pathD) ? pathD : [pathD])) {
            const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            p.setAttribute('d', d);
            p.setAttribute('stroke-linecap', 'round');
            p.setAttribute('stroke-linejoin', 'round');
            svg.appendChild(p);
        }
        return svg;
    }

    function createBookPlaceholder() {
        const box = node('div', null, 'mkt-thumb-fallback');
        box.setAttribute('aria-hidden', 'true');
        box.append(createSvgIcon(['M4 4.5A1.5 1.5 0 0 1 5.5 3H15v13H5.5A1.5 1.5 0 0 0 4 17.5v-13Z', 'M4 15.5A1.5 1.5 0 0 1 5.5 14H15'], ''));
        return box;
    }

    async function api(path, options = {}) {
        const token = localStorage.getItem('access_token');
        const headers = new Headers(options.headers || {});
        headers.set('Accept', 'application/json');
        if (token) headers.set('Authorization', `Bearer ${token}`);
        if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
        const response = await fetch(base + path, {...options, headers, credentials: 'include'});
        const result = await response.json().catch(() => ({}));
        if (!response.ok || !result.success) {
            const err = new Error(result.message || `请求失败（${response.status}）`);
            err.status = response.status;
            throw err;
        }
        return result.data;
    }

    function message(text, tone = '') {
        const notice = $('notice');
        if (!text) {
            notice.textContent = '';
            delete notice.dataset.tone;
            return;
        }
        if (tone) notice.dataset.tone = tone;
        else if (/失败|无效|错误|冲突|未就绪|无法|请先/.test(text)) notice.dataset.tone = 'error';
        else if (/完成|已保存|已将|重算/.test(text)) notice.dataset.tone = 'success';
        else notice.dataset.tone = 'info';
        notice.textContent = text;
    }

    function button(label, action, className = '') {
        const el = node('button', label, className);
        el.type = 'button';
        el.addEventListener('click', action);
        return el;
    }

    function formatCount(value) {
        if (value === null || value === undefined || value === '') return '—';
        const text = String(value);
        if (/^-?\d+$/.test(text)) {
            try { return BigInt(text).toLocaleString('zh-CN'); } catch (_) { return text; }
        }
        const number = Number(value);
        return Number.isFinite(number) ? new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2}).format(number) : text;
    }

    function formatTimestamp(value) {
        if (!value) return '—';
        const date = new Date(value);
        if (!Number.isFinite(date.getTime())) return String(value);
        const parts = new Intl.DateTimeFormat('zh-CN', {
            timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
        }).formatToParts(date);
        const part = type => parts.find(item => item.type === type)?.value || '';
        return `${part('year')}-${part('month')}-${part('day')} ${part('hour')}:${part('minute')}`;
    }

    function formatShortTime(value) {
        if (!value) return '—';
        const date = new Date(value);
        if (!Number.isFinite(date.getTime())) return String(value);
        const parts = new Intl.DateTimeFormat('zh-CN', {
            timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
            hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
        }).formatToParts(date);
        const part = type => parts.find(item => item.type === type)?.value || '';
        return `${part('month')}-${part('day')} ${part('hour')}:${part('minute')}`;
    }

    function formatDate(value) {
        if (!value || value === '—') return '—';
        const match = String(value).match(/^(\d{4})-(\d{2})-(\d{2})$/);
        return match ? `${match[1]}年${Number(match[2])}月${Number(match[3])}日` : formatTimestamp(value);
    }

    function formatDelta(value) {
        if (value === null || value === undefined || value === '') return '—';
        const text = String(value).trim();
        if (/^-?\d+$/.test(text)) {
            try {
                const big = BigInt(text);
                if (big > 0n) return `+${big.toLocaleString('zh-CN')}`;
                return big.toLocaleString('zh-CN');
            } catch (_) { return text; }
        }
        const n = Number(value);
        if (!Number.isFinite(n)) return text;
        return n > 0 ? `+${formatCount(n)}` : formatCount(n);
    }

    function fieldLabel(key) {
        return fieldLabels[key] || String(key).replaceAll('_', ' ');
    }

    function qualityLabel(value) {
        if (value === true) return '可用';
        if (value === false) return '不可用';
        return qualityLabels[value] || reasonLabels[value] || (value ? String(value).replaceAll('_', ' ') : '未标注');
    }

    function valueLabel(key, value) {
        if (value === null || value === undefined || value === '') return '未提供';
        if (typeof value === 'boolean') return value ? '是' : '否';
        if (identifierDetailFields.has(key)) return String(value);
        if (key === 'platform') return platformLabel(value);
        if (key === 'business_date' || key.endsWith('_date')) return formatDate(value);
        if (key.endsWith('_at') || key === 'computed_at') return formatTimestamp(value);
        if (key === 'decision') return decisionLabel(value);
        if (key === 'selection_status') return mktStatusLabel(value);
        if (key === 'tag_source') return ({auto_rules: '规则自动打标', ai: 'AI 智能打标', manual: '人工校准'}[value] || value);
        if (key === 'metric_scope' || key === 'scope') return scopeLabels[value] || String(value);
        if (key === 'kind') return kindLabels[value] || String(value);
        if (key === 'quality' || key === 'reason') return qualityLabel(value);
        if (key === 'status') return ({pending: '待处理', running: '计算中', completed: '已完成', failed: '失败', candidate: '候选', accepted: '已接收', committed: '已完成', rejected: '已拒绝'}[value] || String(value));
        if (typeof value === 'number' || (typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value))) return formatCount(value);
        return String(value);
    }

    function sourceLabel(seriesKey) {
        const source = String(seriesKey || '').split(':')[0];
        return sourceLabels[source] || '导入数据';
    }

    function categoryText(categories) {
        return (categories || []).map(category => category.path || category.name).filter(Boolean).join(' · ');
    }

    function openDetail(title, content) {
        $('detail-title').textContent = title;
        $('detail-body').replaceChildren(content);
        if (!$('detail').open) $('detail').showModal();
    }

    function appendDetailItems(parent, data, depth = 0, parentKey = '') {
        if (!data || typeof data !== 'object') return;
        const items = Object.entries(data).filter(([key]) => !hiddenDetailFields.has(key));
        const grid = node('div', null, 'detail-grid');
        let added = 0;
        for (const [key, value] of items) {
            if (value && typeof value === 'object' && !Array.isArray(value)) {
                const section = node('section', null, 'detail-section');
                section.append(node('h3', fieldLabel(key)));
                appendDetailItems(section, value, depth + 1, key);
                parent.append(section);
                continue;
            }
            if (Array.isArray(value)) {
                const item = node('div', null, 'detail-item');
                item.append(
                    node('span', fieldLabel(key), 'detail-label'),
                    node('span', value.map(entry => reasonLabels[entry] || qualityLabels[entry] || String(entry)).join('、') || '—', 'detail-value')
                );
                grid.append(item); added++; continue;
            }
            const item = node('div', null, 'detail-item');
            item.append(node('span', fieldLabel(key), 'detail-label'));
            const link = (key === 'spu_link' || key === 'source_url') ? createExternalLink(value, '在新标签页打开链接 ↗', 'detail-value detail-link') : null;
            if (link) {
                item.append(link);
            } else {
                const formatted = (key === 'quality' || key === 'reason' || key === 'eligible')
                    ? valueLabel(key, value)
                    : (parentKey === 'quality' ? qualityLabel(value) : valueLabel(key, value));
                item.append(node('span', formatted, 'detail-value'));
            }
            grid.append(item);
            added++;
        }
        if (added) parent.append(grid);
        if (!items.length && depth === 0) parent.append(node('p', '暂无可展示的详情', 'empty'));
    }

    function detail(title, data) {
        const body = node('div');
        appendDetailItems(body, data);
        openDetail(title, body);
    }

    function showContext(data) {
        state.contextData = data;
        const contextEl = $('context');
        const headerBadge = $('header-freshness');
        const text = data.run_id
            ? `已计算 ${formatDate(data.start_date)} 至 ${formatDate(data.end_date)} · 更新于 ${formatTimestamp(data.computed_at)}`
            : '尚未生成分析结果';

        contextEl.replaceChildren(document.createTextNode(text));
        if (data.is_stale) {
            contextEl.append(node('span', '数据有更新，待重算', 'context-pill-warn'));
        }
        if (data.date_computed === false) {
            contextEl.append(node('span', '所选日期尚未计算', 'context-pill-warn'));
        }

        if (headerBadge) {
            headerBadge.hidden = false;
            headerBadge.className = `header-freshness${data.is_stale ? ' is-stale' : ''}`;
            headerBadge.textContent = data.run_id
                ? (data.is_stale ? `分析待重算 · 已覆盖至 ${formatDate(data.end_date)}` : `分析区间 ${formatDate(data.start_date)} – ${formatDate(data.end_date)}`)
                : '尚未生成分析';
        }
    }

    function updateTabBadges(data) {
        const counts = {
            accounts: data.account_count,
            marketplace: data.marketplace_book_count
        };
        for (const [tabName, count] of Object.entries(counts)) {
            const badge = document.querySelector(`[data-tab-count="${tabName}"]`);
            if (!badge) continue;
            if (count != null && Number(count) > 0) {
                badge.textContent = formatCount(count);
                badge.hidden = false;
            } else {
                badge.hidden = true;
            }
        }
    }

    function switchTab(nextTab) {
        const target = document.querySelector(`#tabs button[data-tab="${CSS.escape(nextTab)}"]`);
        if (!target) return;
        state.tab = nextTab;
        state.page = 1;
        syncTabFilterVisibility();
        for (const el of $('tabs').querySelectorAll('button')) {
            el.setAttribute('aria-selected', String(el === target));
        }
        target.scrollIntoView({behavior: 'smooth', inline: 'nearest', block: 'nearest'});
        message('');
        if (state.tab === 'marketplace' && !state.mktTracks.length) {
            loadMarketplaceFilters().catch(() => {});
        }
        load();
    }

    function syncTabFilterVisibility() {
        const tab = state.tab;
        if ($('platform-filter-label')) $('platform-filter-label').hidden = !['accounts', 'trends'].includes(tab);
        $('scope-label').hidden = tab !== 'products';
        $('decision-label').hidden = !['candidates', 'decisions'].includes(tab);
        $('business-date-label').hidden = ['decisions', 'trends'].includes(tab);
        $('business-date-title').textContent = tab === 'accounts' ? '详情基准日期' : '业务日期';
        const visibleOption = $('decision-filter')?.querySelector('option[value="visible"]');
        if (visibleOption) {
            visibleOption.hidden = tab === 'decisions';
            if (tab === 'decisions' && $('decision-filter').value === 'visible') {
                $('decision-filter').value = 'all';
            } else if (tab === 'candidates' && $('decision-filter').value === 'all') {
                // Keep explicit user choice when already viewing all
            }
        }
        syncResetButtonVisibility();
    }

    function syncResetButtonVisibility() {
        const hasFilters = state.categoryIds.size > 0 || Boolean(state.accountId) || Boolean(state.platform);
        $('reset-filters').hidden = !hasFilters;
    }

    function renderSummarySkeleton() {
        $('summary').replaceChildren(...Array.from({length: 5}, () => node('div', null, 'metric-skeleton')));
    }

    async function summary() {
        if (!$('summary').children.length) renderSummarySkeleton();
        let data;
        try {
            data = await api('/dashboard');
        } catch (error) {
            $('summary').replaceChildren();
            throw error;
        }
        const items = [
            {label: '监测账号', value: data.account_count, targetTab: 'accounts'},
            {label: '橱窗商品', value: data.listing_count, targetTab: 'products'},
            {label: '对标视频', value: data.video_count, targetTab: 'videos'},
            {label: '选品库图书', value: data.marketplace_book_count || 0, targetTab: 'marketplace'},
            {label: '最近数据日期', value: data.latest_observed_date || '—', isDate: true}
        ];
        $('summary').replaceChildren(...items.map(item => {
            const el = node('div', null, `metric${item.isDate ? ' metric-date' : ''}${item.targetTab ? ' is-clickable' : ''}`);
            if (item.targetTab) {
                el.tabIndex = 0;
                el.setAttribute('role', 'button');
                el.setAttribute('aria-label', `${item.label}：${formatCount(item.value)}，点击切换到对应栏目`);
                const activate = () => switchTab(item.targetTab);
                el.addEventListener('click', activate);
                el.addEventListener('keydown', e => {
                    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); activate(); }
                });
            }
            const head = node('div', null, 'metric-head');
            head.append(node('span', item.label));
            if (item.targetTab) head.append(node('span', '查看 →', 'metric-hint'));
            el.append(head, node('strong', item.isDate ? formatDate(item.value) : formatCount(item.value)));
            return el;
        }));
        if (!$('business-date').value && data.latest_observed_date) $('business-date').value = data.latest_observed_date;
        updateTabBadges(data);
        showContext(data);
    }

    async function history(resource, id, title) {
        openDetail(title, node('p', '正在读取历史观测…', 'empty'));
        try {
            const result = await api(`/${resource}/${encodeURIComponent(id)}/history?page_size=20`);
            const body = node('div');
            body.append(node('p', `最近显示 ${result.items.length} 条，共 ${formatCount(result.total)} 条；时间按北京时间展示。`, 'history-intro'));
            for (const item of result.items) {
                const article = node('article', null, 'history-card');
                const head = node('div', null, 'history-card-head');
                const heading = node('div');
                heading.append(node('h3', formatDate(item.business_date)), node('p', `采集时间 ${formatTimestamp(item.observed_at)}`));
                const kind = kindLabels[item.kind] || '观测记录';
                const scope = item.metric_scope ? ` · ${scopeLabels[item.metric_scope] || '未区分'}` : '';
                head.append(heading, node('span', `${kind}${scope} · ${sourceLabel(item.series_key)}`, 'history-source'));
                const values = node('div', null, 'history-values');
                for (const [key, value] of Object.entries(item.values || {})) {
                    const card = node('div', null, 'value-card');
                    const row = node('div', null, 'value-row');
                    card.append(node('span', fieldLabel(key), 'value-label'));
                    row.append(
                        node('span', valueLabel(key, value), 'value-number'),
                        node('span', qualityLabel(item.quality?.[key]), `quality-chip${item.quality?.[key] === 'unknown' ? ' quality-muted' : ''}`)
                    );
                    card.append(row);
                    values.append(card);
                }
                article.append(head, values);
                body.append(article);
            }
            if (!result.items.length) body.append(node('p', '暂无历史数据', 'empty'));
            $('detail-body').replaceChildren(body);
        } catch (error) {
            $('detail-body').replaceChildren(renderErrorBox(error.message, () => history(resource, id, title)));
        }
    }

    async function accountDetail(account) {
        const body = node('div');
        const toolbar = node('div', null, 'relationship-toolbar');
        const tabs = node('div', null, 'relationship-tabs');
        const search = document.createElement('input');
        search.type = 'search';
        search.placeholder = '搜索书名或橱窗商品名';
        search.setAttribute('aria-label', '搜索书名或橱窗商品名');
        const summaryEl = node('p', '正在读取图书与销量…', 'relationship-summary');
        const note = node('p', '', 'relationship-note');
        const results = node('div', null, 'relationship-results');
        const pager = node('div', null, 'relationship-pagination');
        pager.hidden = true;

        let page = 1;
        let total = 0;
        let view = 'products';
        let modalSeq = 0;
        let modalController = null;
        const pageSize = 50;

        const previous = button('上一页', () => { if (page > 1) { page--; render(); } });
        const pageLabel = node('span', '');
        const next = button('下一页', () => { if (page * pageSize < total) { page++; render(); } });
        const searchButton = button('搜索', () => { page = 1; render(); });
        const productsTab = button('图书与销量', () => selectView('products'));
        const videosTab = button('视频与互动', () => selectView('videos'));
        productsTab.className = 'selected';
        productsTab.setAttribute('aria-pressed', 'true');
        videosTab.setAttribute('aria-pressed', 'false');
        tabs.append(productsTab, videosTab);
        toolbar.append(tabs, search, searchButton);
        pager.append(previous, pageLabel, next);
        body.append(toolbar, summaryEl, note, results, pager);
        openDetail(`${account.name} · 图书与销量`, body);

        async function render() {
            modalController?.abort();
            modalController = new AbortController();
            const seq = ++modalSeq;
            const currentView = view;

            summaryEl.textContent = currentView === 'products' ? '正在读取图书与销量…' : '正在读取视频与互动…';
            note.textContent = '';
            results.replaceChildren(node('p', '正在读取…', 'empty'));
            pager.hidden = true;

            const params = new URLSearchParams({page, page_size: pageSize});
            const businessDate = $('business-date').value;
            if (businessDate) params.set('date', businessDate);
            if (search.value.trim()) params.set('q', search.value.trim());

            try {
                const data = await api(`/accounts/${encodeURIComponent(account.id)}/${currentView}?${params}`, {
                    signal: modalController.signal
                });
                if (seq !== modalSeq || currentView !== view) return;

                total = data.total;
                summaryEl.textContent = `截至 ${formatDate(data.business_date)} · 共 ${formatCount(total)} ${currentView === 'products' ? '种频道橱窗商品' : '条频道视频'}`;
                note.textContent = data.analysis_covers_date
                    ? '累计数据来自最近观测；日增量来自连续日期计算。点击“历史”可查看逐日观测。'
                    : '累计数据来自最近观测；所选日期尚无增长计算结果时，日增量会显示“未计算”。点击“历史”可查看逐日观测。';

                const table = node('table', null, 'relationship-table');
                const head = node('thead');
                const header = node('tr');
                const labels = currentView === 'products'
                    ? ['图书与橱窗商品', '累计销量', '日增量', '观测日期', '']
                    : ['视频', '累计点赞 / 新增', '累计转发 / 新增', '累计评论 / 新增', '观测日期', ''];
                for (const label of labels) header.append(node('th', label));
                head.append(header);
                const rows = node('tbody');

                for (const item of data.items) {
                    const row = node('tr');
                    if (currentView === 'products') {
                        const product = node('td', null, 'relationship-product');
                        product.append(node('strong', item.book_title || item.listing_title || '未命名商品'));
                        if (item.book_title && item.listing_title && item.book_title !== item.listing_title) {
                            product.append(node('span', `橱窗商品：${item.listing_title}`));
                        }
                        if (item.author || item.publisher) {
                            product.append(node('span', [item.author, item.publisher].filter(Boolean).join(' · ')));
                        }
                        const sales = metricCell(item.cumulative_sales, item.sales_delta, item.sales_quality, item.sales_delta_reason);
                        const actions = node('td');
                        actions.append(button('历史', () => history('account-listings', item.account_listing_id, `${item.book_title || item.listing_title} · 销量历史`)));
                        row.append(product, sales.total, sales.delta, node('td', formatDate(item.record_date)), actions);
                    } else {
                        const title = node('td', null, 'relationship-product relationship-video-title');
                        title.append(node('strong', item.title || '未命名视频'));
                        if (item.published_at) title.append(node('span', `发布于 ${formatDate(item.published_at)}`));
                        const likes = metricCell(item.likes, item.likes_delta, item.metric_quality?.likes, item.delta_quality?.likes);
                        const shares = metricCell(item.shares, item.shares_delta, item.metric_quality?.shares, item.delta_quality?.shares);
                        const comments = metricCell(item.comments, item.comments_delta, item.metric_quality?.comments, item.delta_quality?.comments);
                        const actions = node('td');
                        actions.append(button('历史', () => history('videos', item.video_id, `${item.title || '视频'} · 互动历史`)));
                        row.append(title, likes.total, shares.total, comments.total, node('td', formatDate(item.record_date)), actions);
                    }
                    rows.append(row);
                }

                if (!data.items.length) {
                    const row = node('tr');
                    const cell = node('td', `没有匹配的${currentView === 'products' ? '频道橱窗商品' : '频道视频'}`, 'relationship-empty');
                    cell.colSpan = labels.length;
                    row.append(cell);
                    rows.append(row);
                }

                table.append(head, rows);
                const wrap = node('div', null, 'relationship-table-wrap');
                wrap.append(table);
                results.replaceChildren(wrap);
                pageLabel.textContent = `第 ${page} 页 / 共 ${formatCount(total)} ${currentView === 'products' ? '种' : '条'}`;
                previous.disabled = page <= 1;
                next.disabled = page * pageSize >= total;
                pager.hidden = total <= pageSize;
            } catch (error) {
                if (error.name === 'AbortError' || seq !== modalSeq) return;
                summaryEl.textContent = '读取失败';
                results.replaceChildren(renderErrorBox(error.message, render));
                pager.hidden = true;
            }
        }

        function metricCell(value, delta, quality, reason) {
            const totalCell = node('td', null, 'relationship-number');
            totalCell.append(node('strong', value == null ? '暂无观测' : formatCount(value)));
            if (quality) totalCell.append(node('span', qualityLabel(quality), 'quality-chip'));
            const deltaCell = node('td', null, 'relationship-number');
            if (delta !== null && delta !== undefined) {
                deltaCell.append(node('strong', formatDelta(delta)));
            } else {
                deltaCell.append(node('span', reason ? qualityLabel(reason) : '未计算', 'relationship-muted'));
            }
            return {total: totalCell, delta: deltaCell};
        }

        function selectView(nextView) {
            productsTab.classList.toggle('selected', nextView === 'products');
            videosTab.classList.toggle('selected', nextView === 'videos');
            productsTab.setAttribute('aria-pressed', String(nextView === 'products'));
            videosTab.setAttribute('aria-pressed', String(nextView === 'videos'));
            search.value = '';
            page = 1;
            view = nextView;
            search.placeholder = nextView === 'products' ? '搜索书名或橱窗商品名' : '搜索视频标题';
            $('detail-title').textContent = `${account.name} · ${nextView === 'products' ? '图书与销量' : '视频与互动'}`;
            render();
        }

        search.addEventListener('keydown', event => { if (event.key === 'Enter') { page = 1; render(); } });
        await render();
    }

    function candidateDetail(row) {
        const evidence = row.evidence || {};
        const body = node('div');
        body.append(
            node('h3', row.video_title || '未命名视频'),
            node('p', `${row.account_name || '—'} · ${row.listing_title || '—'} · ${formatDate(row.business_date)}`, 'history-intro')
        );
        for (const [label, data] of [['商品累计销量', evidence.sales], ['视频累计转发', evidence.shares]]) {
            const section = node('section', null, 'detail-section');
            section.append(node('h3', label));
            const previous = data?.previous || {};
            const current = data?.current || {};
            const grid = node('div', null, 'detail-grid');
            for (const [labelText, point] of [['上次观测', previous], ['本次观测', current]]) {
                const card = node('div', null, 'detail-item');
                card.append(
                    node('span', labelText, 'detail-label'),
                    node('span', `${formatCount(point.value)} · ${formatTimestamp(point.observed_at)}`, 'detail-value'),
                    node('span', qualityLabel(point.quality), 'quality-chip')
                );
                grid.append(card);
            }
            section.append(grid);
            body.append(section);
        }
        body.append(node('p', `同期还有 ${formatCount(evidence.competing_video_count)} 条视频满足条件。`, 'detail-note'));
        body.append(node('p', '以上是同期变化线索，不能证明这些销量由该视频带来。', 'detail-note'));
        openDetail('推荐依据', body);
    }

    function openDecisionNoteModal(row) {
        const id = row.recommendation_id || row.id;
        if (!id) return;
        const form = node('form', null, 'mkt-edit-form');
        const statusSel = document.createElement('select');
        for (const [val, label] of [['saved', '已收藏'], ['to_research', '待研究'], ['dismissed', '已忽略'], ['pending', '待处理']]) {
            statusSel.add(new Option(label, val));
        }
        statusSel.value = row.decision || 'pending';

        const noteInput = document.createElement('textarea');
        noteInput.maxLength = 2000;
        noteInput.value = row.note || '';
        noteInput.placeholder = '记录选题拆解要点、选品判断或暂缓原因（最多 2000 字）';

        const f1 = node('label', '标记状态'); f1.append(statusSel);
        const f2 = node('label', '个人备注'); f2.append(noteInput);

        const actions = node('div', null, 'dialog-form-actions');
        const cancelBtn = button('取消', () => $('detail').close(), 'button button-quiet');
        const submitBtn = node('button', '保存标记', 'button button-primary');
        submitBtn.type = 'submit';
        actions.append(cancelBtn, submitBtn);

        form.append(
            node('p', row.video_title || '未命名视频', 'relationship-summary'),
            node('p', `${row.account_name || '—'} · ${row.listing_title || '—'} · ${formatDate(row.business_date)}`, 'relationship-note'),
            f1, f2, actions
        );

        form.addEventListener('submit', async e => {
            e.preventDefault();
            submitBtn.disabled = true;
            try {
                await api(`/recommendations/${encodeURIComponent(id)}/decision`, {
                    method: 'PUT',
                    body: JSON.stringify({
                        decision: statusSel.value,
                        note: noteInput.value.trim() || null,
                        expected_version: row.decision_version ?? row.version ?? 0
                    })
                });
                $('detail').close();
                message(`已更新为「${decisionLabel(statusSel.value)}」`, 'success');
                await load();
            } catch (error) {
                message(error.message, 'error');
                submitBtn.disabled = false;
            }
        });
        openDetail('编辑标记与备注', form);
    }

    async function quickUpdateDecision(row, status) {
        const id = row.recommendation_id || row.id;
        if (!id) return;
        try {
            await api(`/recommendations/${encodeURIComponent(id)}/decision`, {
                method: 'PUT',
                body: JSON.stringify({
                    decision: status,
                    note: row.note || null,
                    expected_version: row.decision_version ?? row.version ?? 0
                })
            });
            message(`已标记为「${decisionLabel(status)}」`, 'success');
            await load();
        } catch (error) {
            message(error.message, 'error');
        }
    }

    function decisionActions(row) {
        const current = row.decision || 'pending';
        const makeBtn = (label, targetStatus, activeClass) => {
            const isActive = current === targetStatus;
            const btn = button(label, () => quickUpdateDecision(row, targetStatus), isActive ? activeClass : '');
            if (isActive) btn.setAttribute('aria-pressed', 'true');
            return btn;
        };
        return [
            makeBtn('收藏', 'saved', 'is-active'),
            makeBtn('待研究', 'to_research', 'is-active-blue'),
            makeBtn('忽略', 'dismissed', 'is-active-muted'),
            button(row.note ? '改备注' : '备注', () => openDecisionNoteModal(row)),
            ...(current !== 'pending' ? [button('重置', () => quickUpdateDecision(row, 'pending'))] : [])
        ];
    }

    function renderLoadingSkeleton(count = 6) {
        const wrap = node('div', null, 'skeleton-grid');
        for (let i = 0; i < count; i++) wrap.append(node('div', null, 'skeleton-card'));
        return wrap;
    }

    function renderErrorBox(errText, retryFn) {
        const box = node('div', null, 'error-state');
        box.append(node('p', errText || '数据读取失败，请稍后重试。'));
        if (retryFn) {
            const actions = node('div', null, 'empty-actions');
            actions.append(button('重新加载', retryFn, 'button button-quiet button-sm'));
            box.append(actions);
        }
        return box;
    }

    function renderAccountCard(row) {
        const snap = row.latest_snapshot;
        const values = snap?.values || {};
        const card = node('article', null, 'intel-card');
        const top = node('div', null, 'intel-card-top');

        const badges = node('div', null, 'intel-badges');
        if (row.platform) badges.append(node('span', platformLabel(row.platform), row.platform === 'douyin' ? 'tag tag-blue' : 'tag tag-muted'));
        if (row.location) badges.append(node('span', row.location, 'tag tag-muted'));
        if (row.is_ai_content === true) badges.append(node('span', 'AI 标注', 'tag tag-blue'));
        for (const cat of (row.categories || []).slice(0, 3)) {
            badges.append(node('span', cat.name || cat.path, 'tag'));
        }
        if ((row.categories || []).length > 3) {
            badges.append(node('span', `+${row.categories.length - 3}`, 'tag tag-muted'));
        }
        if (!badges.children.length) badges.append(node('span', '未分类赛道', 'tag tag-muted'));

        top.append(badges, node('h3', row.name || '未命名账号', 'intel-title'));
        if (row.bio) top.append(node('p', row.bio, 'intel-bio'));
        card.append(top);

        const strip = node('div', null, 'intel-metrics');
        const addMetric = (label, value, cls = '') => {
            const m = node('div', null, `intel-metric${cls ? ' ' + cls : ''}`);
            m.append(node('span', label), node('strong', value));
            strip.append(m);
        };
        addMetric('橱窗销量', formatCount(values.total_sales));
        addMetric('橱窗评分', valueLabel('showcase_rating', values.showcase_rating));
        addMetric('跟买人数', formatCount(values.buyers_count));
        addMetric('在售 / 作品', `${formatCount(values.total_products)} / ${formatCount(values.total_posts)}`);
        card.append(strip);

        const footer = node('div', null, 'intel-footer');
        footer.append(node('span', snap?.business_date ? `最近观测 ${formatDate(snap.business_date)}` : '暂无快照日期', 'intel-footer-meta'));
        const actions = node('div', null, 'entry-actions');
        actions.append(
            button('查看图书与视频', () => accountDetail(row), 'is-primary-action'),
            button('查看历史', () => history('accounts', row.id, `${row.name} · 历史记录`))
        );
        footer.append(actions);
        card.append(footer);
        return card;
    }

    function extractQualityBadges(row) {
        const found = new Set();
        for (const qVal of Object.values(row.quality || {})) {
            if (qVal && qVal !== 'exact') found.add(qVal);
        }
        if (row.deltas) {
            for (const entry of Object.values(row.deltas)) {
                if (entry?.reason) found.add(entry.reason);
            }
        }
        return [...found];
    }

    function renderRankingCard(row, idx, isProduct) {
        const rank = (state.page - 1) * state.size + idx + 1;
        const card = node('article', null, 'intel-card');
        const top = node('div', null, 'intel-card-top');

        const badges = node('div', null, 'intel-badges');
        badges.append(node('span', `#${rank}`, `rank-pill${rank <= 3 ? ' is-top3' : ''}`));
        badges.append(node('span', formatDate(row.business_date), 'tag tag-muted'));
        for (const cat of (row.categories || []).slice(0, 2)) {
            badges.append(node('span', cat.name || cat.path, 'tag'));
        }
        for (const qKey of extractQualityBadges(row).slice(0, 2)) {
            const cls = qKey === 'counter_decrease' ? 'tag-danger' : 'tag-warm';
            badges.append(node('span', qualityLabel(qKey), `tag ${cls}`));
        }

        const title = isProduct ? (row.listing_title || '未命名商品') : (row.video_title || '未命名视频');
        const sub = row.account_name || (isProduct ? '平台商品口径' : '账号未记录');
        top.append(badges, node('h3', title, 'intel-title'), node('p', sub, 'intel-sub'));
        card.append(top);

        const strip = node('div', null, 'intel-metrics');
        const addMetric = (label, value, cls = '') => {
            const m = node('div', null, `intel-metric${cls ? ' ' + cls : ''}`);
            m.append(node('span', label), node('strong', value));
            strip.append(m);
        };

        if (isProduct) {
            const deltaVal = row.sales_delta ?? row.deltas?.cumulative_sales?.signed_delta;
            const num = Number(deltaVal);
            const cls = Number.isFinite(num) && num > 0 ? 'is-positive' : (Number.isFinite(num) && num < 0 ? 'is-danger' : '');
            addMetric('日增销量', formatDelta(deltaVal), cls);
            addMetric('当日累计', formatCount(row.current_values?.cumulative_sales));
            addMetric('观测售价', row.current_values?.price != null ? `¥${row.current_values.price}` : '—');
        } else {
            const sharesDelta = row.shares_delta ?? row.deltas?.shares?.signed_delta;
            const sNum = Number(sharesDelta);
            const sCls = Number.isFinite(sNum) && sNum > 0 ? 'is-positive' : (Number.isFinite(sNum) && sNum < 0 ? 'is-danger' : '');
            addMetric('新增转发', formatDelta(sharesDelta), sCls);
            const likesDelta = row.deltas?.likes?.eligible ? row.deltas.likes.delta : null;
            addMetric('点赞 (日增/累计)', likesDelta != null ? formatDelta(likesDelta) : formatCount(row.current_values?.likes));
            const commentsDelta = row.deltas?.comments?.eligible ? row.deltas.comments.delta : null;
            addMetric('评论 (日增/累计)', commentsDelta != null ? formatDelta(commentsDelta) : formatCount(row.current_values?.comments));
        }
        card.append(strip);

        const footer = node('div', null, 'intel-footer');
        footer.append(node('span', `统计区间 ${formatShortTime(row.window_start)} → ${formatShortTime(row.window_end)}`, 'intel-footer-meta'));
        const actions = node('div', null, 'entry-actions');
        actions.append(button('查看依据', () => detail('增长依据', row)));
        if (isProduct && row.account_listing_id) {
            actions.append(button('查看历史', () => history('account-listings', row.account_listing_id, '商品历史记录')));
        } else if (!isProduct && row.video_id) {
            actions.append(button('查看历史', () => history('videos', row.video_id, '视频历史记录')));
        }
        footer.append(actions);
        card.append(footer);
        return card;
    }

    function renderCandidateCard(row) {
        const status = row.decision || 'pending';
        const card = node('article', null, `intel-card is-${status}`);
        const top = node('div', null, 'intel-card-top');

        const badges = node('div', null, 'intel-badges');
        const statusCls = status === 'saved' ? 'tag' : (status === 'to_research' ? 'tag tag-blue' : (status === 'dismissed' ? 'tag tag-muted' : 'tag tag-warm'));
        badges.append(node('span', decisionLabel(status), statusCls));
        badges.append(node('span', formatDate(row.business_date), 'tag tag-muted'));
        for (const cat of (row.categories || []).slice(0, 2)) {
            badges.append(node('span', cat.name || cat.path, 'tag'));
        }

        top.append(
            badges,
            node('h3', row.video_title || '未命名视频', 'intel-title'),
            node('p', `${row.account_name || '—'} · 关联商品：${row.listing_title || '—'}`, 'intel-sub')
        );
        card.append(top);

        const strip = node('div', null, 'intel-metrics');
        const m1 = node('div', null, 'intel-metric is-positive');
        m1.append(node('span', '商品销量增长'), node('strong', formatDelta(row.sales_delta)));
        const m2 = node('div', null, 'intel-metric is-positive');
        m2.append(node('span', '视频转发增长'), node('strong', formatDelta(row.shares_delta)));
        strip.append(m1, m2);
        if (row.evidence?.competing_video_count != null) {
            const m3 = node('div', null, 'intel-metric');
            m3.append(node('span', '同期竞争视频'), node('strong', `${formatCount(row.evidence.competing_video_count)} 条`));
            strip.append(m3);
        }
        card.append(strip);

        if (row.note) card.append(node('p', `备注：${row.note}`, 'mkt-note'));
        card.append(node('p', '同期变化线索 · 不能证明成交归因', 'intel-disclaimer'));

        const footer = node('div', null, 'intel-footer');
        const leftActions = node('div', null, 'entry-actions');
        leftActions.append(button('查看依据', () => candidateDetail(row), 'is-primary-action'));
        const rightActions = node('div', null, 'entry-actions');
        rightActions.append(...decisionActions(row));
        footer.append(leftActions, rightActions);
        card.append(footer);
        return card;
    }

    function renderDecisionCard(row) {
        const status = row.decision || 'pending';
        const card = node('article', null, `intel-card is-${status}`);
        const top = node('div', null, 'intel-card-top');

        const badges = node('div', null, 'intel-badges');
        const statusCls = status === 'saved' ? 'tag' : (status === 'to_research' ? 'tag tag-blue' : (status === 'dismissed' ? 'tag tag-muted' : 'tag tag-warm'));
        badges.append(node('span', decisionLabel(status), statusCls));

        const validity = row.current_status || '状态未知';
        const validityCls = validity === '当前候选' ? 'tag' : (validity === '当前规则下未入选' ? 'tag tag-warm' : 'tag tag-muted');
        badges.append(node('span', validity, validityCls));
        badges.append(node('span', formatDate(row.business_date), 'tag tag-muted'));

        top.append(
            badges,
            node('h3', row.video_title || '未命名视频', 'intel-title'),
            node('p', `${row.account_name || '—'} · 关联商品：${row.listing_title || '—'}`, 'intel-sub')
        );
        if ((row.categories || []).length) {
            top.append(node('p', `赛道：${categoryText(row.categories)}`, 'intel-sub'));
        }
        card.append(top);

        if (row.note) {
            card.append(node('p', `个人备注：${row.note}`, 'mkt-note'));
        }

        const footer = node('div', null, 'intel-footer');
        footer.append(node('span', row.updated_at ? `标记于 ${formatTimestamp(row.updated_at)}` : '', 'intel-footer-meta'));
        const actions = node('div', null, 'entry-actions');
        actions.append(
            button('查看记录', () => detail('标记详情', row)),
            ...(row.recommendation_id ? decisionActions(row) : [])
        );
        footer.append(actions);
        card.append(footer);
        return card;
    }

    function renderEmptyResults(result) {
        const box = node('div', null, 'empty');
        let msg = '当前筛选条件下暂无数据。';
        if (['products', 'videos', 'candidates'].includes(state.tab) && result?.date_computed === false && result?.end_date) {
            msg = `所选日期尚未计算，最近可查看的已计算截止日期为 ${formatDate(result.end_date)}。`;
        } else if (state.tab === 'candidates') {
            msg = '当前筛选条件下暂无候选线索，可切换“标记筛选”为「全部」或调整日期后再查。';
        } else {
            msg = '当前筛选条件下暂无数据，可调整赛道、频道或业务日期后再查看。';
        }
        box.append(node('p', msg));

        const actions = node('div', null, 'empty-actions');
        if (result?.date_computed === false && result?.end_date) {
            actions.append(button(`切换到 ${formatDate(result.end_date)}`, () => {
                $('business-date').value = result.end_date;
                state.page = 1;
                load();
            }, 'button button-quiet button-sm'));
        }
        if (state.categoryIds.size || state.accountId) {
            actions.append(button('清空赛道与频道筛选', resetStandardFilters, 'button button-quiet button-sm'));
        }
        if (state.tab === 'candidates' && $('decision-filter').value !== 'all') {
            actions.append(button('查看全部标记状态', () => {
                $('decision-filter').value = 'all';
                state.page = 1;
                load();
            }, 'button button-quiet button-sm'));
        }
        if (actions.children.length) box.append(actions);
        return box;
    }

    async function list(seq, tabAtStart, signal) {
        const date = $('business-date').value;
        const paths = {
            accounts: '/accounts',
            products: '/rankings/products',
            videos: '/rankings/videos',
            candidates: '/recommendations',
            decisions: '/decisions'
        };
        const params = new URLSearchParams({page: state.page, page_size: state.size});
        for (const categoryId of state.categoryIds) params.append('category_id', categoryId);
        if (state.accountId) params.set('account_id', state.accountId);
        if (state.platform && tabAtStart === 'accounts') params.set('platform', state.platform);
        if (date && ['products', 'videos', 'candidates'].includes(tabAtStart)) params.set('date', date);
        if (tabAtStart === 'products') params.set('scope', $('scope').value);
        if (tabAtStart === 'candidates') params.set('decision', $('decision-filter').value);
        if (tabAtStart === 'decisions') {
            const df = $('decision-filter').value;
            if (['pending', 'saved', 'dismissed', 'to_research'].includes(df)) params.set('decision', df);
        }

        const result = await api(`${paths[tabAtStart]}?${params}`, {signal});
        if (seq !== activeLoadSeq || tabAtStart !== state.tab) return;

        if ('run_id' in result) showContext(result);
        state.total = result.total;
        const titles = {
            accounts: '账号概览',
            products: '商品动销榜',
            videos: '视频互动榜',
            candidates: '推荐候选',
            decisions: '我的标记'
        };
        $('results-title').textContent = titles[tabAtStart] || '浏览结果';
        $('results-subtitle').textContent = tabSubtitles[tabAtStart] || '';
        $('result-count').textContent = `共 ${formatCount(result.total)} 条`;

        const rows = result.items.map((row, idx) => {
            if (tabAtStart === 'accounts') return renderAccountCard(row);
            if (tabAtStart === 'products') return renderRankingCard(row, idx, true);
            if (tabAtStart === 'videos') return renderRankingCard(row, idx, false);
            if (tabAtStart === 'candidates') return renderCandidateCard(row);
            return renderDecisionCard(row);
        });

        const content = $('content');
        if (rows.length) {
            const grid = node('div', null, 'entries-grid');
            grid.append(...rows);
            content.replaceChildren(grid);
        } else {
            content.replaceChildren(renderEmptyResults(result));
        }

        const totalPages = Math.max(1, Math.ceil(state.total / state.size));
        $('pagination').hidden = state.total <= state.size;
        $('page').textContent = `第 ${state.page} / ${totalPages} 页 · 共 ${formatCount(state.total)} 条`;
        $('prev').disabled = state.page <= 1;
        $('next').disabled = state.page * state.size >= state.total;
    }

    async function loadCategories() {
        const result = await api('/filters');
        state.categoryOptions = result.categories || [];
        state.accountOptions = result.accounts || [];
        const accountSelect = $('account-filter');
        const validAccounts = new Set(state.accountOptions.map(account => account.id));
        if (state.accountId && !validAccounts.has(state.accountId)) state.accountId = '';
        accountSelect.replaceChildren(new Option('全部频道', ''));
        for (const account of state.accountOptions) accountSelect.add(new Option(account.name, account.id));
        accountSelect.value = state.accountId;
        const validIds = new Set(state.categoryOptions.map(category => category.id));
        state.categoryIds = new Set([...state.categoryIds].filter(id => validIds.has(id)));
        renderCategoryOptions();
        renderCategorySelection();
        syncResetButtonVisibility();
    }

    function renderCategoryOptions() {
        const query = $('category-search').value.trim().toLocaleLowerCase();
        const categories = state.categoryOptions.filter(category => !query || `${category.name} ${category.path}`.toLocaleLowerCase().includes(query));
        const options = $('category-options');
        if (!categories.length) {
            options.replaceChildren(node('p', '没有找到匹配的赛道', 'empty'));
            return;
        }
        const rows = categories.map(category => {
            const label = node('label', null, 'category-option');
            label.style.paddingLeft = `${7 + Math.min(category.depth || 0, 5) * 13}px`;
            const checkbox = document.createElement('input');
            checkbox.type = 'checkbox';
            checkbox.checked = state.categoryIds.has(category.id);
            checkbox.dataset.categoryId = category.id;
            const copy = node('span', null, 'category-option-copy');
            copy.append(node('span', category.name, 'category-option-name'));
            if (category.parent_id) {
                const parentPath = category.path.slice(0, -(category.name.length + 3));
                copy.append(node('span', parentPath, 'category-option-path'));
            }
            label.append(checkbox, copy, node('span', `${formatCount(category.account_count)} 个账号`, 'category-option-count'));
            checkbox.addEventListener('change', () => {
                if (checkbox.checked) state.categoryIds.add(category.id);
                else state.categoryIds.delete(category.id);
                state.page = 1;
                renderCategorySelection();
                syncResetButtonVisibility();
                load();
            });
            return label;
        });
        options.replaceChildren(...rows);
    }

    function renderCategorySelection() {
        const selected = state.categoryOptions.filter(category => state.categoryIds.has(category.id));
        $('category-summary').textContent = selected.length ? `已选 ${selected.length} 个赛道` : '全部赛道';
        $('category-selection-count').textContent = selected.length ? `已选择 ${selected.length} 项 · 命中任一项` : '未选择赛道';
        const chips = selected.map(category => {
            const chip = node('span', null, 'selected-category');
            chip.title = category.path;
            chip.append(node('span', category.path));
            const remove = button('×', () => {
                state.categoryIds.delete(category.id);
                const checkbox = $('category-options').querySelector(`[data-category-id="${CSS.escape(category.id)}"]`);
                if (checkbox) checkbox.checked = false;
                state.page = 1;
                renderCategorySelection();
                syncResetButtonVisibility();
                load();
            });
            remove.setAttribute('aria-label', `移除赛道：${category.path}`);
            chip.append(remove);
            return chip;
        });
        $('selected-categories').replaceChildren(...chips);
    }

    function resetStandardFilters() {
        state.categoryIds.clear();
        state.accountId = '';
        state.platform = '';
        $('account-filter').value = '';
        if ($('platform-filter')) $('platform-filter').value = '';
        $('category-options').querySelectorAll('input[type="checkbox"]').forEach(cb => { cb.checked = false; });
        state.page = 1;
        renderCategorySelection();
        syncResetButtonVisibility();
        load();
    }

    function setCategoryMenu(open) {
        $('category-menu').hidden = !open;
        $('category-toggle').setAttribute('aria-expanded', String(open));
        if (open) $('category-search').focus();
    }

    function syncMktNumericBadge() {
        const ids = ['mkt-min-comm', 'mkt-max-comm', 'mkt-min-comm-yuan', 'mkt-min-sales', 'mkt-min-price', 'mkt-max-price', 'mkt-min-good'];
        const count = ids.filter(id => $(id)?.value.trim() !== '').length;
        const badge = $('mkt-advanced-count');
        if (!badge) return;
        badge.textContent = String(count);
        badge.hidden = count === 0;
    }

    function renderMktTracks() {
        const container = $('mkt-tracks');
        if (!container) return;
        const total = state.mktTracks.reduce((acc, t) => acc + (t.count || 0), 0);
        const makeChip = (name, label, sub) => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `track-chip${state.mktSelectedTrack === name ? ' selected' : ''}`;
            btn.setAttribute('aria-pressed', String(state.mktSelectedTrack === name));
            btn.append(document.createTextNode(label));
            if (sub) btn.append(node('span', sub));
            btn.addEventListener('click', () => {
                state.mktSelectedTrack = name;
                state.page = 1;
                renderMktTracks();
                load();
            });
            return btn;
        };
        const chips = [makeChip('', '全部赛道', total ? `(${formatCount(total)})` : '')];
        for (const t of state.mktTracks) {
            chips.push(makeChip(t.name, t.name, ` ${formatCount(t.count)} · 高佣${formatCount(t.high_comm_count || 0)}`));
        }
        container.replaceChildren(...chips);
    }

    async function loadMarketplaceFilters() {
        const data = await api('/marketplace/filters');
        state.mktTracks = data.tracks || [];
        const sc = data.status_counts || {};
        $('mkt-context').textContent = data.total_books
            ? `选品库共收录 ${formatCount(data.total_books)} 本图书（拟测品 ${formatCount(sc.candidate || 0)} · 测品中 ${formatCount(sc.testing || 0)} · 已剔除 ${formatCount(sc.excluded || 0)}）${data.latest_captured_at ? ' · 最新采集 ' + formatTimestamp(data.latest_captured_at) : ''}`
            : '选品库暂无图书数据，请使用「wx-store-helper」采集后从「数据导入」上传 JSON。';
        renderMktTracks();
    }

    function openMarketplaceEdit(item) {
        const form = node('form', null, 'mkt-edit-form');
        const trackSel = document.createElement('select');
        const tracks = Array.from(new Set([...MKT_TRACK_CHOICES, item.primary_track].filter(Boolean)));
        for (const t of tracks) trackSel.add(new Option(t, t));
        trackSel.value = item.primary_track || '综合读物';

        const statusSel = document.createElement('select');
        for (const [val, label] of [['inbox', '待筛选'], ['candidate', '拟测品'], ['testing', '测品中'], ['excluded', '已剔除']]) {
            statusSel.add(new Option(label, val));
        }
        statusSel.value = item.selection_status || 'inbox';

        const tagsInput = document.createElement('input');
        tagsInput.type = 'text';
        tagsInput.value = (item.track_tags || []).join(', ');
        tagsInput.placeholder = '多个标签用英文逗号分隔，如：养生中医, 拍打养生, 高佣精选';

        const noteInput = document.createElement('textarea');
        noteInput.value = item.note || '';
        noteInput.placeholder = '填写选品理由、适用账号（如晓山青首轮测品）或注意事项';

        const k12Label = document.createElement('label');
        k12Label.className = 'mkt-check';
        const k12Chk = document.createElement('input');
        k12Chk.type = 'checkbox';
        k12Chk.checked = Boolean(item.is_k12_edu);
        k12Label.append(k12Chk, document.createTextNode('标记为 K12 教辅（可一键过滤）'));

        const f1 = node('label', '主赛道分类'); f1.append(trackSel);
        const f2 = node('label', '选品状态'); f2.append(statusSel);
        const f3 = node('label', '细分标签'); f3.append(tagsInput);
        const f4 = node('label', '选品备注'); f4.append(noteInput);

        const actions = node('div', null, 'dialog-form-actions');
        const cancelBtn = button('取消', () => $('detail').close(), 'button button-quiet');
        const submitBtn = node('button', '保存修改', 'button button-primary');
        submitBtn.type = 'submit';
        actions.append(cancelBtn, submitBtn);

        form.append(node('p', item.title, 'relationship-summary'), f1, f2, f3, f4, k12Label, actions);
        form.addEventListener('submit', async e => {
            e.preventDefault();
            submitBtn.disabled = true;
            try {
                const tags = tagsInput.value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
                await api(`/marketplace/items/${encodeURIComponent(item.id)}`, {
                    method: 'PATCH',
                    body: JSON.stringify({
                        primary_track: trackSel.value,
                        selection_status: statusSel.value,
                        track_tags: tags,
                        note: noteInput.value.trim() || null,
                        is_k12_edu: k12Chk.checked
                    })
                });
                $('detail').close();
                message('选品标记与分类已保存', 'success');
                await Promise.all([loadMarketplaceFilters(), load()]);
            } catch (err) {
                message(err.message, 'error');
                submitBtn.disabled = false;
            }
        });
        openDetail('修改选品分类与备注', form);
    }

    async function quickUpdateMktStatus(item, nextStatus) {
        try {
            await api(`/marketplace/items/${encodeURIComponent(item.id)}`, {
                method: 'PATCH',
                body: JSON.stringify({selection_status: nextStatus})
            });
            message(`已将《${(item.title || '').slice(0, 18)}》标记为「${mktStatusLabel(nextStatus)}」`, 'success');
            await Promise.all([loadMarketplaceFilters(), load()]);
        } catch (err) {
            message(err.message, 'error');
        }
    }

    function renderMarketplaceCard(item) {
        const card = node('article', null, `mkt-card${item.has_quality_warning ? ' is-warning' : ''}${item.selection_status === 'candidate' ? ' is-candidate' : ''}${item.selection_status === 'testing' ? ' is-testing' : ''}${item.selection_status === 'excluded' ? ' is-excluded' : ''}`);
        const top = node('div', null, 'mkt-card-top');
        const thumbUrl = safeHttpUrl(item.head_image);
        if (thumbUrl) {
            const img = document.createElement('img');
            img.className = 'mkt-thumb';
            img.loading = 'lazy';
            img.alt = item.title || '';
            img.src = thumbUrl;
            img.addEventListener('error', () => {
                img.replaceWith(createBookPlaceholder());
            }, {once: true});
            top.append(img);
        } else {
            top.append(createBookPlaceholder());
        }

        const headInfo = node('div', null, 'mkt-head-info');
        const badges = node('div', null, 'mkt-badges');
        badges.append(node('span', item.primary_track || '未分类', 'badge-track'));
        badges.append(node('span', mktStatusLabel(item.selection_status), `badge-status status-${item.selection_status || 'inbox'}`));
        if (item.is_k12_edu) badges.append(node('span', 'K12教辅', 'tag tag-muted'));
        if (item.number_of_promoters != null && Number(item.number_of_promoters) <= 10) {
            badges.append(node('span', '低竞争蓝海', 'badge-blueocean'));
        }
        if (item.has_quality_warning) badges.append(node('span', '官方限流预警', 'badge-warn'));
        headInfo.append(badges, node('h3', item.title, 'mkt-title'));

        const shopBits = [item.shop_name || '未知店铺'];
        if (item.shop_score != null) shopBits.push(`评分 ${item.shop_score}${item.shop_score_level_text || ''}`);
        if (item.guarantees?.length) shopBits.push(item.guarantees.slice(0, 2).join('/'));
        headInfo.append(node('p', shopBits.join(' · '), 'mkt-shop'));
        top.append(headInfo);
        card.append(top);

        const strip = node('div', null, 'mkt-metrics-strip');
        const commLow = (item.commission_rate_pct ?? 0) < 10;
        const commHigh = (item.commission_rate_pct ?? 0) >= 30;
        const addMetric = (label, value, cls = '') => {
            const m = node('div', null, `mkt-metric${cls ? ' ' + cls : ''}`);
            m.append(node('span', label), node('strong', value));
            strip.append(m);
        };
        addMetric('到手价', item.price_yuan != null ? `¥${item.price_yuan}` : '—');
        addMetric('佣金率 / 单赚', item.commission_rate_pct != null ? `${item.commission_rate_pct}% · ¥${item.commission_yuan ?? 0}` : '—', commHigh ? 'is-highlight' : (commLow ? 'is-low' : ''));
        addMetric('月销 / 达人', `${formatCount(item.monthly_sales)} / ${formatCount(item.number_of_promoters)}`);
        addMetric('好评率', item.good_evaluation_rate_pct != null ? `${item.good_evaluation_rate_pct}%` : '—');
        card.append(strip);

        if (item.track_tags?.length) {
            const tagsRow = node('div', null, 'mkt-tags-row');
            for (const t of item.track_tags.slice(0, 6)) tagsRow.append(node('span', t, 'mkt-tag'));
            card.append(tagsRow);
        }
        if (item.has_quality_warning && item.quality_warning_tips?.length) {
            card.append(node('p', `⚠ ${item.quality_warning_tips[0]}`, 'mkt-warning-box'));
        }
        if (item.note) {
            card.append(node('p', `备注：${item.note}`, 'mkt-note'));
        }

        const actions = node('div', null, 'mkt-card-actions');
        if (state.isAdmin) {
            if (item.selection_status !== 'candidate') actions.append(button('设为拟测', () => quickUpdateMktStatus(item, 'candidate')));
            if (item.selection_status !== 'testing') actions.append(button('设为测品', () => quickUpdateMktStatus(item, 'testing')));
            if (item.selection_status !== 'excluded') actions.append(button('剔除', () => quickUpdateMktStatus(item, 'excluded')));
            else actions.append(button('还原', () => quickUpdateMktStatus(item, 'inbox')));
            actions.append(button('分类/备注', () => openMarketplaceEdit(item)));
        }
        const spuLink = createExternalLink(item.spu_link, '商品链接 ↗');
        if (spuLink) actions.append(spuLink);
        actions.append(button('详情', () => detail(item.title, item)));
        card.append(actions);
        return card;
    }

    async function loadMarketplaceList(seq, tabAtStart, signal) {
        const params = new URLSearchParams({page: state.page, page_size: 24, books_only: 'true'});
        if (state.mktSelectedTrack) params.set('track', state.mktSelectedTrack);
        const q = $('mkt-q').value.trim();
        if (q) params.set('q', q);
        for (const [elId, key] of [
            ['mkt-min-comm', 'min_commission_rate'], ['mkt-max-comm', 'max_commission_rate'],
            ['mkt-min-comm-yuan', 'min_commission_yuan'], ['mkt-min-sales', 'min_monthly_sales'],
            ['mkt-min-price', 'min_price'], ['mkt-max-price', 'max_price'], ['mkt-min-good', 'min_good_rate']
        ]) {
            const val = $(elId).value.trim();
            if (val !== '') params.set(key, val);
        }
        params.set('status', $('mkt-status').value);
        params.set('sort', $('mkt-sort').value);
        if ($('mkt-exclude-k12').checked) params.set('exclude_k12', 'true');
        if ($('mkt-exclude-warnings').checked) params.set('exclude_warnings', 'true');

        const result = await api(`/marketplace/items?${params}`, {signal});
        if (seq !== activeLoadSeq || tabAtStart !== state.tab) return;

        state.total = result.total;
        state.size = 24;
        $('results-title').textContent = state.mktSelectedTrack ? `选品广场 · ${state.mktSelectedTrack}` : '选品广场 · 全部图书';
        $('results-subtitle').textContent = tabSubtitles.marketplace;
        $('result-count').textContent = `共 ${formatCount(result.total)} 本`;

        const cards = result.items.map(renderMarketplaceCard);
        const content = $('content');
        if (cards.length) {
            const grid = node('div', null, 'mkt-grid');
            grid.append(...cards);
            content.replaceChildren(grid);
        } else {
            const emptyBox = node('div', null, 'empty');
            emptyBox.append(node('p', '当前筛选条件下没有匹配的图书，可放宽佣金、好评或赛道条件后再查。'));
            const resetActs = node('div', null, 'empty-actions');
            resetActs.append(button('重置选品条件', () => {
                document.querySelector('#marketplace-panel [data-preset="reset"]')?.click();
            }, 'button button-quiet button-sm'));
            emptyBox.append(resetActs);
            content.replaceChildren(emptyBox);
        }

        const totalPages = Math.max(1, Math.ceil(state.total / 24));
        $('pagination').hidden = state.total <= 24;
        $('page').textContent = `第 ${state.page} / ${totalPages} 页 · 共 ${formatCount(state.total)} 本`;
        $('prev').disabled = state.page <= 1;
        $('next').disabled = state.page * 24 >= state.total;
    }

    function imports(seq, signal) {
        $('pagination').hidden = true;
        const layout = node('div', null, 'imports-layout');
        const topGrid = node('div', null, 'imports-grid');

        // 1. 微信小店选品 JSON 导入
        const mktCard = node('section', null, 'import-card');
        mktCard.append(
            node('h2', '导入微信小店选品 JSON'),
            node('p', '支持上传 WX Store Helper 导出的 wx-store-books-*.json 或 wx-store-full-*.json；重复 SPU 自动更新销量与佣金，并保留已手工标注的分类与备注。')
        );
        const mktFileBox = node('div', null, 'import-file-box');
        const mktFile = document.createElement('input');
        mktFile.type = 'file';
        mktFile.accept = '.json,application/json';
        const skipWrap = document.createElement('label');
        skipWrap.className = 'mkt-check';
        const skipChk = document.createElement('input');
        skipChk.type = 'checkbox';
        skipChk.checked = true;
        skipWrap.append(skipChk, document.createTextNode('自动跳过非图书类目杂品（如拖鞋、日用品等）'));
        mktFileBox.append(mktFile, skipWrap);

        const mktOut = node('p', '选择插件导出的选品 JSON 文件即可导入', 'import-output');
        const goMktBtn = button('去「选品广场」检索', () => switchTab('marketplace'), 'button button-quiet button-sm');
        goMktBtn.hidden = true;

        const mktImportBtn = button('导入选品并自动打标', async () => {
            if (!mktFile.files[0]) { message('请先选择插件导出的 JSON 文件', 'error'); return; }
            mktImportBtn.disabled = true;
            mktOut.textContent = '正在上传并自动分类打标…';
            try {
                const body = new FormData();
                body.set('file', mktFile.files[0]);
                body.set('skip_non_books', skipChk.checked ? 'true' : 'false');
                const res = await api('/marketplace/import', {method: 'POST', body});
                const tracksSummary = Object.entries(res.track_counts || {}).map(([k, v]) => `${k}:${v}`).join(' · ');
                mktOut.textContent = `导入完成：新增 ${res.created_items} 本，更新 ${res.updated_items} 本，跳过 ${res.skipped_items} 条。赛道分布：${tracksSummary || '—'}`;
                goMktBtn.hidden = false;
                message('选品导入与自动分类完成', 'success');
                await Promise.all([summary(), loadMarketplaceFilters()]);
            } catch (err) {
                mktOut.textContent = err.message;
                message('选品导入失败', 'error');
            } finally {
                mktImportBtn.disabled = false;
            }
        }, 'button button-primary button-sm');

        const retagBtn = button('重算自动标签', async () => {
            retagBtn.disabled = true;
            try {
                const res = await api('/marketplace/retag', {method: 'POST', body: JSON.stringify({force_rules: false})});
                mktOut.textContent = `已重算 ${res.updated} 条自动打标商品（人工修改的分类保持不变）。`;
                await loadMarketplaceFilters();
            } catch (err) {
                mktOut.textContent = err.message;
            } finally {
                retagBtn.disabled = false;
            }
        }, 'button button-quiet button-sm');

        const mktActs = node('div', null, 'import-actions-row');
        mktActs.append(mktImportBtn, retagBtn, goMktBtn);
        mktCard.append(mktFileBox, mktActs, mktOut);

        // 2. 对标账号观测数据导入
        const obsCard = node('section', null, 'import-card');
        obsCard.append(
            node('h2', '导入对标账号观测数据'),
            node('p', '选择数据文件后先预览。文件有冲突或不合格记录时，整批不会写入，确保历史事实不可被污染。')
        );
        const obsFileBox = node('div', null, 'import-file-box');
        const file = document.createElement('input');
        file.type = 'file';
        file.accept = '.json,application/json';
        obsFileBox.append(file);

        const output = node('p', '尚未预览', 'import-output');
        const confirm = button('确认导入', async () => {
            if (!state.preview || file.files[0] !== state.previewFile) return;
            confirm.disabled = true;
            try {
                const body = new FormData();
                body.set('file', state.previewFile);
                body.set('payload_hash', state.preview.payload_hash);
                body.set('expected_revision', state.preview.input_revision);
                body.set('idempotency_key', state.previewKey);
                const result = await api('/observations/commit', {method: 'POST', body});
                output.textContent = `导入完成：新增 ${result.created_observations} 条，重复 ${result.duplicate_observations} 条。`;
                state.preview = null;
                message('导入完成，请计算需要查看的日期', 'success');
                await summary();
                await loadCategories();
            } catch (error) {
                message(error.message, 'error');
                confirm.disabled = false;
            }
        }, 'button button-primary button-sm');
        confirm.disabled = true;

        const preview = button('预览文件', async () => {
            if (!file.files[0]) { message('请选择文件', 'error'); return; }
            try {
                const body = new FormData();
                body.set('file', file.files[0]);
                const result = await api('/observations/preview', {method: 'POST', body});
                state.preview = result;
                state.previewFile = file.files[0];
                state.previewKey = crypto.randomUUID();
                output.textContent = `新增观测 ${result.created_observations} 条，重复 ${result.duplicate_observations} 条。`;
                confirm.disabled = false;
                message('预览完成', 'info');
            } catch (error) {
                state.preview = null;
                confirm.disabled = true;
                output.textContent = error.message;
                message('预览失败', 'error');
            }
        }, 'button button-quiet button-sm');

        file.addEventListener('change', () => {
            state.preview = null;
            state.previewFile = null;
            state.previewKey = null;
            confirm.disabled = true;
        });

        const obsActs = node('div', null, 'import-actions-row');
        obsActs.append(preview, confirm);
        obsCard.append(obsFileBox, obsActs, output);
        topGrid.append(mktCard, obsCard);

        // 3. 增长计算与候选规则并排
        const bottomGrid = node('div', null, 'imports-grid');
        const calcCard = node('section', null, 'import-card');
        calcCard.append(node('h2', '计算增长与候选'), node('p', '选择连续日期范围，最长 31 天；计算结果用于榜单和候选池。'));
        const dateRow = node('div', null, 'import-date-row');
        const start = document.createElement('input'); start.type = 'date'; start.value = $('business-date').value;
        const end = document.createElement('input'); end.type = 'date'; end.value = $('business-date').value;
        const startLabel = node('label', '开始日期'); startLabel.append(start);
        const endLabel = node('label', '结束日期'); endLabel.append(end);
        dateRow.append(startLabel, endLabel);

        let calculationKey = null;
        let calculationRange = '';
        const run = button('开始计算', async () => {
            try {
                run.disabled = true;
                const range = `${start.value}:${end.value}`;
                if (range !== calculationRange) { calculationRange = range; calculationKey = crypto.randomUUID(); }
                message('正在提交计算', 'info');
                let job = await api('/analysis-runs', {
                    method: 'POST',
                    headers: {'Idempotency-Key': calculationKey},
                    body: JSON.stringify({start_date: start.value, end_date: end.value})
                });
                for (let attempts = 0; ['pending', 'running'].includes(job.status) && attempts < 90; attempts++) {
                    message(`计算${job.status === 'pending' ? '排队中' : '进行中'}，请稍候`, 'info');
                    await new Promise(resolve => setTimeout(resolve, 2000));
                    job = await api(`/analysis-runs/${encodeURIComponent(job.id)}`);
                }
                if (job.status === 'completed') {
                    message('计算完成', 'success');
                    calculationRange = '';
                    await summary();
                } else if (job.status === 'failed') {
                    calculationRange = '';
                    throw new Error(job.error_code === 'stale_input' ? '计算期间数据发生变化，请重新计算' : '计算失败，请查看运行状态');
                } else {
                    message('计算仍在进行，可稍后刷新查看', 'info');
                }
            } catch (error) {
                message(error.message, 'error');
            } finally {
                run.disabled = false;
            }
        }, 'button button-primary button-sm');
        calcCard.append(dateRow, node('div', null, 'import-actions-row'));
        calcCard.lastChild.append(run);

        const rulesBox = node('section', null, 'import-card');
        rulesBox.append(node('h2', '候选规则'), node('p', '商品销量必须增长；视频新增转发需严格大于下列阈值。数据不足时不会自动推荐。'));
        const threshold = document.createElement('input');
        threshold.type = 'number'; threshold.min = '0'; threshold.max = '1000000000'; threshold.step = '1'; threshold.disabled = true;
        const priority = document.createElement('input');
        priority.type = 'text'; priority.maxLength = 2000; priority.placeholder = '多个来源使用英文逗号分隔'; priority.disabled = true;
        let rulesVersion = null;
        const saveRules = button('保存规则', async () => {
            const value = Number(threshold.value);
            if (!Number.isSafeInteger(value) || value < 0 || value > 1000000000) {
                message('请输入有效的转发阈值', 'error');
                return;
            }
            try {
                saveRules.disabled = true;
                const sources = priority.value.split(',').map(x => x.trim()).filter(Boolean);
                const updated = await api('/rules', {
                    method: 'PATCH',
                    body: JSON.stringify({expected_version: rulesVersion, shares_threshold: value, source_priority: sources})
                });
                rulesVersion = updated.version;
                message('规则已保存，数据需要重新计算', 'success');
                await summary();
            } catch (error) {
                message(error.message, 'error');
            } finally {
                saveRules.disabled = false;
            }
        }, 'button button-primary button-sm');
        saveRules.disabled = true;
        const tLabel = node('label', '新增转发阈值'); tLabel.append(threshold);
        const pLabel = node('label', '来源优先级（可留空）'); pLabel.append(priority);
        const rActs = node('div', null, 'import-actions-row'); rActs.append(saveRules);
        rulesBox.append(tLabel, pLabel, rActs);
        bottomGrid.append(calcCard, rulesBox);

        // 4. 最近导入记录
        const batchBox = node('section', null, 'import-batches-card');
        batchBox.append(node('h2', '最近导入记录'), node('p', '正在读取记录…', 'intel-sub'));
        layout.append(topGrid, bottomGrid, batchBox);
        $('content').replaceChildren(layout);

        api('/rules', {signal}).then(rules => {
            if (seq !== activeLoadSeq || state.tab !== 'imports') return;
            rulesVersion = rules.version;
            threshold.value = String(rules.shares_threshold);
            priority.value = rules.source_priority.join(', ');
            threshold.disabled = false;
            priority.disabled = false;
            saveRules.disabled = false;
        }).catch(error => {
            if (error.name !== 'AbortError') rulesBox.append(node('p', error.message, 'intel-sub'));
        });

        Promise.allSettled([
            api('/batches?page_size=10', {signal}),
            api('/marketplace/batches?page_size=10', {signal})
        ]).then(([obsRes, mktRes]) => {
            if (seq !== activeLoadSeq || state.tab !== 'imports') return;
            batchBox.replaceChildren(node('h2', '最近导入记录'));
            const itemsGrid = node('div', null, 'entries-grid');

            if (mktRes.status === 'fulfilled' && mktRes.value?.items?.length) {
                for (const b of mktRes.value.items) {
                    const card = node('article', null, 'intel-card');
                    const top = node('div', null, 'intel-card-top');
                    const badges = node('div', null, 'intel-badges');
                    badges.append(node('span', '选品库导入', 'tag'), node('span', formatTimestamp(b.received_at), 'tag tag-muted'));
                    top.append(badges, node('h3', b.filename || b.source || '微信小店选品 JSON', 'intel-title'));
                    top.append(node('p', `总计 ${formatCount(b.total_items)} · 新增 ${formatCount(b.created_items)} · 更新 ${formatCount(b.updated_items)} · 跳过 ${formatCount(b.skipped_items)}`, 'intel-sub'));
                    card.append(top);
                    itemsGrid.append(card);
                }
            }

            if (obsRes.status === 'fulfilled' && obsRes.value?.items?.length) {
                for (const batch of obsRes.value.items) {
                    const statusMap = {committed: '已完成', rejected: '已拒绝', failed: '失败', accepted: '处理中'};
                    const statusLabel = statusMap[batch.status] || batch.status;
                    const counts = batch.counts || {};
                    const card = node('article', null, 'intel-card');
                    const top = node('div', null, 'intel-card-top');
                    const badges = node('div', null, 'intel-badges');
                    badges.append(
                        node('span', '观测数据导入', 'tag tag-blue'),
                        node('span', statusLabel, batch.status === 'committed' ? 'tag' : 'tag tag-warm'),
                        node('span', formatTimestamp(batch.received_at), 'tag tag-muted')
                    );
                    top.append(
                        badges,
                        node('h3', `${sourceLabels[batch.source] || '导入数据'}`, 'intel-title'),
                        node('p', `新增观测 ${formatCount(counts.created_observations)} · 重复 ${formatCount(counts.duplicate_observations)}${batch.error_summary?.message ? ' · ' + batch.error_summary.message : ''}`, 'intel-sub')
                    );
                    card.append(top);
                    itemsGrid.append(card);
                }
            }

            if (itemsGrid.children.length) {
                batchBox.append(itemsGrid);
            } else if (obsRes.status === 'rejected' && mktRes.status === 'rejected') {
                batchBox.append(renderErrorBox(obsRes.reason?.message || '读取导入记录失败', () => load()));
            } else {
                batchBox.append(node('p', '暂无导入记录', 'empty'));
            }
        });
    }

    const TREND_PALETTE = [
        '#1e624e', '#1d4ed8', '#d97706', '#dc2626', '#7c3aed',
        '#0f766e', '#db2777', '#0284c7', '#65a30d', '#ea580c',
        '#4f46e5', '#0d9488', '#be185d', '#2563eb', '#ca8a04',
        '#475569', '#059669', '#9333ea', '#e11d48', '#0891b2'
    ];

    const TREND_METRICS = {
        total_sales: '橱窗累计销量',
        buyers_count: '跟买人数',
        repeat_customers: '回头客数'
    };

    function destroyTrendsChart() {
        if (trendsChartInstance) {
            trendsChartInstance.destroy();
            trendsChartInstance = null;
        }
    }

    function parseMetricNum(raw) {
        if (raw == null || raw === '' || typeof raw === 'boolean') return null;
        const num = Number(String(raw).trim().replace(/,/g, ''));
        return Number.isFinite(num) ? num : null;
    }

    function shortDateLabel(iso) {
        if (!iso) return '—';
        const parts = String(iso).slice(0, 10).split('-');
        return parts.length === 3 ? `${parts[1]}-${parts[2]}` : String(iso);
    }

    function hexToRgba(hex, alpha) {
        const clean = hex.replace('#', '');
        const r = parseInt(clean.slice(0, 2), 16);
        const g = parseInt(clean.slice(2, 4), 16);
        const b = parseInt(clean.slice(4, 6), 16);
        return `rgba(${r}, ${g}, ${b}, ${alpha})`;
    }

    async function fetchTrendsDataFallback(params, signal) {
        const listParams = new URLSearchParams({page: 1, page_size: 100});
        for (const cid of state.categoryIds) listParams.append('category_id', cid);
        if (state.accountId) listParams.set('account_id', state.accountId);
        const accountsRes = await api(`/accounts?${listParams}`, {signal});
        let accounts = accountsRes.items || [];
        if (state.platform) {
            accounts = accounts.filter(a => a.platform === state.platform);
        }
        const metric = state.trends.metric;
        const startDt = state.trends.startDate || '';
        const endDt = state.trends.endDate || '';
        const dateSet = new Set();
        const series = [];

        const concurrency = 6;
        let cursor = 0;
        async function worker() {
            while (cursor < accounts.length) {
                const idx = cursor++;
                const acc = accounts[idx];
                const hist = await api(`/accounts/${encodeURIComponent(acc.id)}/history?page=1&page_size=50`, {signal});
                const obs = (hist.items || []).slice().sort((a, b) => {
                    const cmpDate = String(a.business_date || '').localeCompare(String(b.business_date || ''));
                    if (cmpDate !== 0) return cmpDate;
                    return String(a.observed_at || '').localeCompare(String(b.observed_at || ''));
                });
                const points = {};
                for (const row of obs) {
                    const d = String(row.business_date || '').slice(0, 10);
                    if (!d) continue;
                    if (startDt && d < startDt) continue;
                    if (endDt && d > endDt) continue;
                    const val = parseMetricNum(row.values?.[metric]);
                    if (val == null) continue;
                    points[d] = val;
                    dateSet.add(d);
                }
                const days = Object.keys(points).sort();
                if (!days.length) continue;
                const firstDate = days[0];
                const latestDate = days[days.length - 1];
                series.push({
                    id: acc.id,
                    name: acc.name,
                    platform: acc.platform,
                    categories: acc.categories || [],
                    points,
                    first_date: firstDate,
                    first_value: points[firstDate],
                    latest_date: latestDate,
                    latest_value: points[latestDate],
                    delta: days.length >= 2 ? points[latestDate] - points[firstDate] : null,
                    observation_count: days.length
                });
            }
        }
        await Promise.all(Array.from({length: Math.min(concurrency, accounts.length || 1)}, worker));
        series.sort((a, b) => {
            const ad = a.delta != null ? 1 : 0;
            const bd = b.delta != null ? 1 : 0;
            if (ad !== bd) return bd - ad;
            if (a.delta != null && b.delta != null && a.delta !== b.delta) return b.delta - a.delta;
            if (a.latest_value !== b.latest_value) return b.latest_value - a.latest_value;
            return String(a.name || '').localeCompare(String(b.name || ''));
        });
        return {
            metric,
            dates: Array.from(dateSet).sort(),
            accounts: series,
            total_accounts: series.length,
            _fallback: true
        };
    }

    const TREND_INTERVAL_PALETTE = [
        '#94a3b8', '#7aa695', '#3d8b70', '#1e624e', '#0f766e',
        '#1d4ed8', '#d97706', '#b45309', '#7c3aed', '#db2777'
    ];

    function daysBetweenIso(startIso, endIso) {
        if (!startIso || !endIso) return 0;
        const [y1, m1, d1] = String(startIso).slice(0, 10).split('-').map(Number);
        const [y2, m2, d2] = String(endIso).slice(0, 10).split('-').map(Number);
        if (!y1 || !y2) return 0;
        const ms = Date.UTC(y2, m2 - 1, d2) - Date.UTC(y1, m1 - 1, d1);
        return Math.max(0, Math.round(ms / 86400000));
    }

    function enrichAccountStats(acc) {
        const sortedDays = Object.keys(acc.points || {}).sort();
        const daysSpan = daysBetweenIso(acc.first_date, acc.latest_date);
        const avgPerDay = (acc.delta != null && daysSpan > 0) ? (acc.delta / daysSpan) : null;
        const intervals = [];
        for (let i = 1; i < sortedDays.length; i++) {
            const from = sortedDays[i - 1];
            const to = sortedDays[i];
            const days = daysBetweenIso(from, to);
            const delta = acc.points[to] - acc.points[from];
            intervals.push({
                from,
                to,
                days,
                delta,
                avgPerDay: days > 0 ? delta / days : null
            });
        }
        return {...acc, sortedDays, daysSpan, avgPerDay, intervals};
    }

    function formatRate(val) {
        if (val == null || !Number.isFinite(val)) return '—';
        const rounded = Math.abs(val) >= 100 ? Math.round(val) : Math.round(val * 10) / 10;
        const absText = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1}).format(Math.abs(rounded));
        if (rounded > 0) return `+${absText}/天`;
        if (rounded < 0) return `-${absText}/天`;
        return '0/天';
    }

    function buildIntervalBins(dates) {
        const bins = [];
        for (let i = 1; i < dates.length; i++) {
            const from = dates[i - 1];
            const to = dates[i];
            bins.push({
                key: `${from}->${to}`,
                from,
                to,
                days: daysBetweenIso(from, to),
                label: `${shortDateLabel(from)}→${shortDateLabel(to)}`
            });
        }
        return bins;
    }

    function attributeIntervalsToBins(acc, bins) {
        const bucket = bins.map(() => ({value: 0, spans: []}));
        if (!bins.length) return bucket;
        for (const seg of acc.intervals) {
            let idx = bins.findIndex(b => b.to === seg.to);
            if (idx === -1) idx = bins.findIndex(b => b.to >= seg.to);
            if (idx === -1) idx = bins.length - 1;
            const crossSpan = bins[idx].from !== seg.from;
            bucket[idx].value += seg.delta;
            bucket[idx].spans.push({...seg, crossSpan});
        }
        return bucket;
    }

    function createBarEndLabelPlugin(labelsByRow, fontFamily) {
        return {
            id: 'trendsBarEndLabels',
            afterDatasetsDraw(chart) {
                const {ctx, scales} = chart;
                const yScale = scales.y;
                if (!yScale) return;
                ctx.save();
                ctx.font = `600 11.5px ${fontFamily}`;
                ctx.textBaseline = 'middle';
                labelsByRow.forEach((entry, rowIdx) => {
                    if (!entry) return;
                    let maxX = chart.scales.x.getPixelForValue(0);
                    let minX = maxX;
                    chart.data.datasets.forEach((ds, dsIdx) => {
                        const meta = chart.getDatasetMeta(dsIdx);
                        if (meta.hidden) return;
                        const el = meta.data[rowIdx];
                        if (!el) return;
                        const val = Number(ds.data[rowIdx] || 0);
                        if (val >= 0 && el.x > maxX) maxX = el.x;
                        if (val < 0 && el.x < minX) minX = el.x;
                    });
                    const y = yScale.getPixelForValue(rowIdx);
                    ctx.fillStyle = entry.color || '#182724';
                    if (entry.negative) {
                        ctx.textAlign = 'right';
                        ctx.fillText(entry.text, minX - 6, y);
                    } else {
                        ctx.textAlign = 'left';
                        ctx.fillText(entry.text, maxX + 8, y);
                    }
                });
                ctx.restore();
            }
        };
    }

    function pickScopedTrendAccounts(data) {
        const all = (data?.accounts || []).map(enrichAccountStats);
        if (state.accountId) return all;
        if (state.trends.selectedIds instanceof Set) {
            return all.filter(a => state.trends.selectedIds.has(a.id));
        }
        const byDeltaDesc = list => list.slice().sort((a, b) => {
            const ad = a.delta != null ? 1 : 0;
            const bd = b.delta != null ? 1 : 0;
            if (ad !== bd) return bd - ad;
            if (a.delta != null && b.delta != null && a.delta !== b.delta) return b.delta - a.delta;
            return b.latest_value - a.latest_value;
        });
        const byRateDesc = list => list.slice().sort((a, b) => {
            const ar = a.avgPerDay != null ? 1 : 0;
            const br = b.avgPerDay != null ? 1 : 0;
            if (ar !== br) return br - ar;
            if (a.avgPerDay != null && b.avgPerDay != null && a.avgPerDay !== b.avgPerDay) return b.avgPerDay - a.avgPerDay;
            return b.latest_value - a.latest_value;
        });
        const bySalesDesc = list => list.slice().sort((a, b) => b.latest_value - a.latest_value);
        switch (state.trends.scope) {
            case 'delta_top10': {
                const multi = byDeltaDesc(all.filter(a => a.observation_count >= 2));
                return (multi.length ? multi : bySalesDesc(all)).slice(0, 10);
            }
            case 'delta_top15': {
                const multi = byDeltaDesc(all.filter(a => a.observation_count >= 2));
                return (multi.length ? multi : bySalesDesc(all)).slice(0, 15);
            }
            case 'rate_top10': {
                const multi = byRateDesc(all.filter(a => a.avgPerDay != null));
                return (multi.length ? multi : bySalesDesc(all)).slice(0, 10);
            }
            case 'sales_top10': return bySalesDesc(all).slice(0, 10);
            case 'sales_top20': return bySalesDesc(all).slice(0, 20);
            case 'multi_only': return byDeltaDesc(all.filter(a => a.observation_count >= 2));
            case 'all':
            default: return bySalesDesc(all);
        }
    }

    function renderTrendsView() {
        destroyTrendsChart();
        const data = state.trends.data;
        const container = $('content');
        if (!data || !(data.accounts || []).length) {
            $('result-count').textContent = '共 0 个账号';
            const emptyBox = renderEmptyResults({});
            if (state.trends.startDate || state.trends.endDate) {
                const actions = emptyBox.querySelector('.empty-actions') || (() => {
                    const el = node('div', null, 'empty-actions');
                    emptyBox.append(el);
                    return el;
                })();
                actions.append(button('切回全部时间', () => {
                    state.trends.startDate = '';
                    state.trends.endDate = '';
                    load();
                }, 'button button-quiet button-sm'));
            }
            container.replaceChildren(emptyBox);
            return;
        }

        const allAccounts = data.accounts.map(enrichAccountStats);
        const visibleAccounts = pickScopedTrendAccounts(data);
        const dates = data.dates || [];
        const bins = buildIntervalBins(dates);
        const binColor = idx => {
            if (bins.length <= 1) return '#1e624e';
            const paletteIdx = Math.max(0, Math.min(
                TREND_INTERVAL_PALETTE.length - 1,
                Math.round((idx / (bins.length - 1)) * (Math.min(bins.length, 5) - 1))
            ));
            // Emphasize latest intervals with deep greens, older ones with lighter sage/slate
            const revPalette = ['#cbd5e1', '#94b8aa', '#5c9d85', '#2f7a61', '#154738'];
            const latestPalette = revPalette.slice(revPalette.length - Math.min(bins.length, revPalette.length));
            return idx < latestPalette.length ? latestPalette[idx] : TREND_INTERVAL_PALETTE[idx % TREND_INTERVAL_PALETTE.length];
        };
        const metricLabel = TREND_METRICS[data.metric] || '数值';
        const multiCount = allAccounts.filter(a => a.observation_count >= 2).length;
        $('result-count').textContent = `显示 ${formatCount(visibleAccounts.length)} / ${formatCount(allAccounts.length)} 个账号 · ${dates.length} 个采样日`;

        const layout = node('div', null, 'trends-layout');

        // 1. 工具栏
        const bar = node('div', null, 'trends-toolbar');
        const modeGroup = node('div', null, 'trends-segmented');
        modeGroup.setAttribute('role', 'group');
        modeGroup.setAttribute('aria-label', '图表类型');
        const modes = [
            {id: 'delta', label: '净增排行'},
            {id: 'line', label: '折线趋势'},
            {id: 'bar', label: '分组柱状'}
        ];
        for (const m of modes) {
            const btn = button(m.label, () => {
                if (state.trends.chartType === m.id) return;
                state.trends.chartType = m.id;
                renderTrendsView();
            }, state.trends.chartType === m.id ? 'is-active' : '');
            btn.setAttribute('aria-pressed', String(state.trends.chartType === m.id));
            modeGroup.append(btn);
        }

        const controls = node('div', null, 'trends-controls');

        const metricWrap = node('label', null, 'trends-control');
        metricWrap.append(node('span', '指标'));
        const metricSel = document.createElement('select');
        for (const [k, label] of Object.entries(TREND_METRICS)) {
            const opt = document.createElement('option');
            opt.value = k; opt.textContent = label;
            opt.selected = state.trends.metric === k;
            metricSel.append(opt);
        }
        metricSel.addEventListener('change', () => {
            state.trends.metric = metricSel.value;
            load();
        });
        metricWrap.append(metricSel);

        const scopeWrap = node('label', null, 'trends-control');
        scopeWrap.append(node('span', '显示范围'));
        const scopeSel = document.createElement('select');
        for (const [k, label] of [
            ['delta_top10', '净增 Top 10'],
            ['delta_top15', '净增 Top 15'],
            ['rate_top10', '日均净增 Top 10'],
            ['sales_top10', '销量 Top 10'],
            ['sales_top20', '销量 Top 20'],
            ['multi_only', `全部多日账号 (${multiCount})`],
            ['all', `全部账号 (${allAccounts.length})`]
        ]) {
            const opt = document.createElement('option');
            opt.value = k; opt.textContent = label;
            opt.selected = state.trends.scope === k;
            scopeSel.append(opt);
        }
        scopeSel.disabled = Boolean(state.accountId);
        scopeSel.addEventListener('change', () => {
            state.trends.scope = scopeSel.value;
            state.trends.selectedIds = null;
            renderTrendsView();
        });
        scopeWrap.append(scopeSel);

        const rangePresets = node('div', null, 'trends-presets');
        rangePresets.setAttribute('role', 'group');
        rangePresets.setAttribute('aria-label', '快捷时间窗口');
        const presetDefs = [
            {label: '12月追踪 (12-10起)', start: '2026-12-10', end: ''},
            {label: '近 7 天 (12-14起)', start: '2026-12-14', end: ''},
            {label: '全部 (含11月)', start: '', end: ''}
        ];
        for (const p of presetDefs) {
            const isActive = state.trends.startDate === p.start && state.trends.endDate === p.end;
            const pBtn = button(p.label, () => {
                if (isActive) return;
                state.trends.startDate = p.start;
                state.trends.endDate = p.end;
                load();
            }, `trends-preset-btn${isActive ? ' is-active' : ''}`);
            pBtn.setAttribute('aria-pressed', String(isActive));
            rangePresets.append(pBtn);
        }

        const rangeWrap = node('div', null, 'trends-date-range');
        const startInput = document.createElement('input');
        startInput.type = 'date';
        startInput.value = state.trends.startDate;
        startInput.setAttribute('aria-label', '起始日期');
        const endInput = document.createElement('input');
        endInput.type = 'date';
        endInput.value = state.trends.endDate;
        endInput.setAttribute('aria-label', '结束日期');
        const applyRange = () => {
            state.trends.startDate = startInput.value;
            state.trends.endDate = endInput.value;
            load();
        };
        startInput.addEventListener('change', applyRange);
        endInput.addEventListener('change', applyRange);
        rangeWrap.append(startInput, node('span', '至', 'trends-range-sep'), endInput);

        controls.append(metricWrap, scopeWrap, rangeWrap);
        bar.append(modeGroup, controls);
        const presetRow = node('div', null, 'trends-subbar');
        presetRow.append(node('span', '时间窗口：', 'trends-subbar-label'), rangePresets);
        if (state.trends.chartType === 'delta') {
            const deltaSub = node('div', null, 'trends-segmented trends-segmented-sm');
            deltaSub.setAttribute('role', 'group');
            deltaSub.setAttribute('aria-label', '净增展示维度');
            for (const dv of [
                {id: 'stacked', label: '按时段拆解'},
                {id: 'avg_day', label: '日均净增 (/天)'},
                {id: 'total', label: '区间总净增'}
            ]) {
                const b = button(dv.label, () => {
                    if (state.trends.deltaView === dv.id) return;
                    state.trends.deltaView = dv.id;
                    renderTrendsView();
                }, state.trends.deltaView === dv.id ? 'is-active' : '');
                b.setAttribute('aria-pressed', String(state.trends.deltaView === dv.id));
                deltaSub.append(b);
            }
            const rightSub = node('div', null, 'trends-subbar-right');
            rightSub.append(node('span', '净增维度：', 'trends-subbar-label'), deltaSub);
            presetRow.append(rightSub);
        }
        layout.append(bar, presetRow);

        // 2. 精炼 KPI 摘要条
        const growers = allAccounts.filter(a => a.delta != null);
        const topGrower = growers.slice().sort((a, b) => b.delta - a.delta)[0];
        const topRate = growers.filter(a => a.avgPerDay != null).sort((a, b) => b.avgPerDay - a.avgPerDay)[0];
        const topTotal = allAccounts.slice().sort((a, b) => b.latest_value - a.latest_value)[0];
        const kpis = node('div', null, 'trends-kpis');
        const addKpi = (label, main, sub, cls = '') => {
            const box = node('div', null, `trends-kpi${cls ? ' ' + cls : ''}`);
            box.append(node('span', label, 'trends-kpi-label'), node('strong', main, 'trends-kpi-value'));
            if (sub) box.append(node('span', sub, 'trends-kpi-sub'));
            kpis.append(box);
        };
        addKpi(
            '时间窗口',
            dates.length ? `${shortDateLabel(dates[0])} → ${shortDateLabel(dates[dates.length - 1])}` : '—',
            `共 ${dates.length} 个采样日 · ${multiCount} 个多日追踪账号`
        );
        addKpi(
            `最高区间净增（${metricLabel}）`,
            topGrower ? formatDelta(topGrower.delta) : '—',
            topGrower ? `${topGrower.name}（${shortDateLabel(topGrower.first_date)}→${shortDateLabel(topGrower.latest_date)} · ${topGrower.daysSpan}天）` : '暂无多日数据',
            topGrower && topGrower.delta > 0 ? 'is-positive' : ''
        );
        addKpi(
            '最快日均增速',
            topRate ? formatRate(topRate.avgPerDay) : '—',
            topRate ? `${topRate.name}（${topRate.daysSpan}天共 ${formatDelta(topRate.delta)}）` : '暂无多日数据',
            topRate && topRate.avgPerDay > 0 ? 'is-positive' : ''
        );
        if (topTotal) {
            addKpi(
                `最高累计（${metricLabel}）`,
                formatCount(topTotal.latest_value),
                `${topTotal.name} · ${formatDate(topTotal.latest_date)}`
            );
        }
        layout.append(kpis);

        if (!state.trends.startDate && dates.some(d => d.startsWith('2026-11'))) {
            const warn = node('div', null, 'trends-data-warning');
            warn.append(node('span', '提醒：当前包含 2026-11-16/11-17 旧批次数据（部分数值为凑整基线且仅隔 1 天），已用每行起止日期与「跨度天数」标出。建议对比近期真实增速时切回「12月追踪 (12-10起)」。'));
            layout.append(warn);
        }

        // 3. 超大图表卡片
        const chartCard = node('section', null, 'trends-chart-card');
        const cardHead = node('div', null, 'trends-chart-head');
        const headCopy = node('div');
        const deltaTitleMap = {
            stacked: `各账号${metricLabel}净增排行（按时间段拆解）`,
            avg_day: `各账号${metricLabel}日均净增排行（/天）`,
            total: `各账号${metricLabel}区间总净增排行`
        };
        const deltaHintMap = {
            stacked: '不同颜色对应不同采样时间段，越深表示越近期的增量；柱尾标注「总净增 · 日均」，Y 轴标注各账号实际观测跨度',
            avg_day: '按「总净增 ÷ 实际跨度天数」折算为日均增速，方便公平对比不同观测跨度的账号',
            total: '按「最新观测值 − 最早观测值」排序；Y 轴已标注各自起止日期与跨度天数'
        };
        const chartTitles = {
            line: `时间 × 账号 × ${metricLabel}（折线趋势）`,
            bar: `时间 × 账号 × ${metricLabel}（分组柱状对比）`,
            delta: deltaTitleMap[state.trends.deltaView] || deltaTitleMap.stacked
        };
        headCopy.append(
            node('h3', chartTitles[state.trends.chartType] || chartTitles.line),
            node('p', state.trends.chartType === 'delta'
                ? (deltaHintMap[state.trends.deltaView] || deltaHintMap.stacked)
                : '点击图例可单独隐藏/显示某条曲线；不同账号采样日期不同，折线自动连接有效观测点', 'trends-chart-hint')
        );
        cardHead.append(headCopy);
        if (state.trends.fallbackMode) {
            cardHead.append(node('span', '兼容模式读取（重启 :5001 后端后加载更快）', 'trends-fallback-pill'));
        }
        chartCard.append(cardHead);

        const canvasWrap = node('div', null, 'trends-canvas-wrap');
        if (state.trends.chartType === 'delta') {
            const deltaRows = visibleAccounts.filter(a => a.delta != null);
            canvasWrap.style.height = `${Math.max(480, deltaRows.length * 48 + 110)}px`;
        } else {
            canvasWrap.style.height = window.innerWidth <= 720 ? '390px' : '540px';
        }
        const canvas = document.createElement('canvas');
        canvas.setAttribute('role', 'img');
        canvas.setAttribute('aria-label', chartTitles[state.trends.chartType] || '账号销量趋势图');
        canvasWrap.append(canvas);
        chartCard.append(canvasWrap);

        // 快速勾选账号芯片
        if (!state.accountId && allAccounts.length > 1) {
            const picker = node('div', null, 'trends-chip-bar');
            const pickerHead = node('div', null, 'trends-chip-head');
            pickerHead.append(node('span', '快速勾选账号对比（点击切换）：', 'trends-chip-title'));
            const quickActions = node('div', null, 'trends-chip-actions');
            if (state.trends.selectedIds) {
                quickActions.append(button('恢复默认范围', () => {
                    state.trends.selectedIds = null;
                    renderTrendsView();
                }, 'button button-ghost button-xs'));
            }
            quickActions.append(button('只看当前前 5', () => {
                state.trends.selectedIds = new Set(visibleAccounts.slice(0, 5).map(a => a.id));
                renderTrendsView();
            }, 'button button-ghost button-xs'));
            pickerHead.append(quickActions);
            picker.append(pickerHead);

            const chipList = node('div', null, 'trends-chips');
            const visibleSet = new Set(visibleAccounts.map(a => a.id));
            const chipPool = allAccounts.slice(0, 36);
            chipPool.forEach(acc => {
                const active = visibleSet.has(acc.id);
                const chip = document.createElement('button');
                chip.type = 'button';
                chip.className = `trends-chip${active ? ' is-selected' : ''}`;
                chip.setAttribute('aria-pressed', String(active));
                const dot = node('span', null, 'trends-chip-dot');
                dot.style.background = active ? TREND_PALETTE[Math.max(0, visibleAccounts.findIndex(v => v.id === acc.id)) % TREND_PALETTE.length] : '#c8d7cd';
                const txt = acc.delta != null
                    ? `${acc.name} (${formatDelta(acc.delta)} · ${acc.daysSpan}天)`
                    : `${acc.name} (${formatCount(acc.latest_value)})`;
                chip.append(dot, node('span', txt));
                chip.addEventListener('click', () => {
                    const next = new Set(visibleAccounts.map(v => v.id));
                    if (next.has(acc.id)) {
                        if (next.size <= 1) return;
                        next.delete(acc.id);
                    } else {
                        next.add(acc.id);
                    }
                    state.trends.selectedIds = next;
                    renderTrendsView();
                });
                chipList.append(chip);
            });
            picker.append(chipList);
            chartCard.append(picker);
        }

        layout.append(chartCard);

        // 4. 对比明细表（完整时间维度）
        const tableCard = node('section', null, 'trends-table-card');
        tableCard.append(node('h3', '图中账号对比明细（含时间跨度与时段拆解）'));
        const tableWrap = node('div', null, 'trends-table-wrap');
        const table = node('table', null, 'trends-table');
        const thead = node('thead');
        const hrow = node('tr');
        for (const h of ['#', '账号', '平台', '起始 → 最新', '跨度', '区间净增', '日均净增', '各时段净增拆解', '操作']) {
            hrow.append(node('th', h));
        }
        thead.append(hrow);
        const tbody = node('tbody');
        const tableRows = state.trends.chartType === 'delta'
            ? visibleAccounts.slice().sort((a, b) => (
                state.trends.deltaView === 'avg_day'
                    ? (b.avgPerDay ?? -Infinity) - (a.avgPerDay ?? -Infinity)
                    : (b.delta ?? -Infinity) - (a.delta ?? -Infinity)
            ))
            : visibleAccounts;
        tableRows.forEach((acc, i) => {
            const tr = node('tr');
            tr.append(node('td', String(i + 1), 'trends-num-muted'));
            const nameTd = node('td', null, 'trends-name-cell');
            const swatch = node('span', null, 'trends-row-dot');
            swatch.style.background = TREND_PALETTE[i % TREND_PALETTE.length];
            nameTd.append(swatch, node('strong', acc.name || '未命名账号'));
            tr.append(nameTd);
            tr.append(node('td', platformLabel(acc.platform)));
            tr.append(node('td', `${formatCount(acc.first_value)} (${shortDateLabel(acc.first_date)}) → ${formatCount(acc.latest_value)} (${shortDateLabel(acc.latest_date)})`, 'trends-num'));
            tr.append(node('td', acc.observation_count >= 2 ? `${acc.daysSpan} 天` : '单日', 'trends-num-muted'));
            const dCls = acc.delta == null ? 'trends-num-muted' : (acc.delta > 0 ? 'trends-delta-pos' : (acc.delta < 0 ? 'trends-delta-neg' : 'trends-num-muted'));
            tr.append(node('td', acc.delta == null ? '仅 1 次' : formatDelta(acc.delta), dCls));
            tr.append(node('td', acc.avgPerDay == null ? '—' : formatRate(acc.avgPerDay), dCls));

            const segTd = node('td', null, 'trends-seg-cell');
            if (!acc.intervals.length) {
                segTd.append(node('span', '—', 'trends-num-muted'));
            } else {
                const segWrap = node('div', null, 'trends-seg-pills');
                acc.intervals.forEach(seg => {
                    const matchedBinIdx = bins.findIndex(b => b.to === seg.to);
                    const pill = node('span', `${shortDateLabel(seg.from)}→${shortDateLabel(seg.to)} ${formatDelta(seg.delta)}`, `trends-seg-pill${seg.delta > 0 ? ' is-pos' : (seg.delta < 0 ? ' is-neg' : '')}`);
                    if (matchedBinIdx >= 0) {
                        pill.style.borderLeftColor = binColor(matchedBinIdx);
                    }
                    segWrap.append(pill);
                });
                segTd.append(segWrap);
            }
            tr.append(segTd);

            const actTd = node('td', null, 'trends-actions-cell');
            actTd.append(
                button('历史', () => history('accounts', acc.id, `${acc.name} · 历史记录`), 'button button-ghost button-xs'),
                button('商品/视频', () => accountDetail(acc), 'button button-ghost button-xs')
            );
            tr.append(actTd);
            tbody.append(tr);
        });
        table.append(thead, tbody);
        tableWrap.append(table);
        tableCard.append(tableWrap);
        layout.append(tableCard);

        container.replaceChildren(layout);

        // 5. 渲染 Chart.js 大图
        if (!window.Chart) {
            canvasWrap.replaceChildren(renderErrorBox('图表库未能加载，请刷新页面重试。', renderTrendsView));
            return;
        }
        const ctx = canvas.getContext('2d');
        const fontFamily = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Microsoft YaHei", sans-serif';

        if (state.trends.chartType === 'delta') {
            const viewMode = state.trends.deltaView || 'stacked';
            const deltaRows = visibleAccounts
                .filter(a => viewMode === 'avg_day' ? a.avgPerDay != null : a.delta != null)
                .sort((a, b) => viewMode === 'avg_day' ? b.avgPerDay - a.avgPerDay : b.delta - a.delta);
            if (!deltaRows.length) {
                canvasWrap.replaceChildren(node('p', '当前所选账号仅各有 1 次观测，暂无可计算的净增；请切换为「折线趋势」或「分组柱状」。', 'empty'));
                return;
            }
            const yLabels = deltaRows.map(a => {
                const name = a.platform === 'douyin' ? `${a.name}（抖音）` : a.name;
                const span = `${shortDateLabel(a.first_date)}→${shortDateLabel(a.latest_date)} · ${a.daysSpan}天`;
                return [name, span];
            });

            if (viewMode === 'stacked' && bins.length >= 1) {
                const attributed = deltaRows.map(a => attributeIntervalsToBins(a, bins));
                const datasets = bins.map((bin, bIdx) => ({
                    label: `${bin.label}（${bin.days}天）`,
                    data: attributed.map(row => row[bIdx].value),
                    backgroundColor: binColor(bIdx),
                    borderColor: '#ffffff',
                    borderWidth: 1,
                    borderRadius: 3,
                    maxBarThickness: 30,
                    _metaByRow: attributed.map(row => row[bIdx])
                }));
                const endLabels = deltaRows.map(a => ({
                    text: `${formatDelta(a.delta)}${a.avgPerDay != null ? `  ·  ${formatRate(a.avgPerDay)}` : ''}`,
                    color: a.delta > 0 ? '#154738' : (a.delta < 0 ? '#991b1b' : '#64748b'),
                    negative: a.delta < 0
                }));
                trendsChartInstance = new window.Chart(ctx, {
                    type: 'bar',
                    data: {labels: yLabels, datasets},
                    plugins: [createBarEndLabelPlugin(endLabels, fontFamily)],
                    options: {
                        indexAxis: 'y',
                        responsive: true,
                        maintainAspectRatio: false,
                        layout: {padding: {right: 128}},
                        interaction: {mode: 'index', axis: 'y', intersect: false},
                        plugins: {
                            legend: {
                                display: true,
                                position: 'top',
                                align: 'start',
                                labels: {
                                    usePointStyle: true,
                                    pointStyle: 'rectRounded',
                                    boxWidth: 12,
                                    padding: 14,
                                    font: {family: fontFamily, size: 12},
                                    color: '#182724'
                                }
                            },
                            tooltip: {
                                backgroundColor: 'rgba(24, 39, 36, 0.94)',
                                padding: 12,
                                titleFont: {family: fontFamily, size: 13, weight: '600'},
                                bodyFont: {family: fontFamily, size: 12},
                                callbacks: {
                                    title: items => {
                                        if (!items.length) return '';
                                        const acc = deltaRows[items[0].dataIndex];
                                        return `${acc.name}（${shortDateLabel(acc.first_date)}→${shortDateLabel(acc.latest_date)} · ${acc.daysSpan}天）`;
                                    },
                                    label: ctxItem => {
                                        const meta = ctxItem.dataset._metaByRow?.[ctxItem.dataIndex];
                                        if (!meta || !meta.spans.length) return null;
                                        const crossNote = meta.spans.some(s => s.crossSpan)
                                            ? `（实际 ${meta.spans.map(s => `${shortDateLabel(s.from)}→${shortDateLabel(s.to)}`).join('、')}）`
                                            : '';
                                        return ` ${ctxItem.dataset.label}：${formatDelta(meta.value)}${crossNote}`;
                                    },
                                    afterBody: items => {
                                        if (!items.length) return '';
                                        const acc = deltaRows[items[0].dataIndex];
                                        return [
                                            `──────────`,
                                            `区间总计：${formatDelta(acc.delta)}（日均 ${formatRate(acc.avgPerDay)}）`,
                                            `累计变化：${formatCount(acc.first_value)} → ${formatCount(acc.latest_value)}`
                                        ];
                                    }
                                }
                            }
                        },
                        scales: {
                            x: {
                                stacked: true,
                                beginAtZero: true,
                                grid: {color: 'rgba(200, 215, 205, 0.45)'},
                                ticks: {font: {family: fontFamily, size: 12}, color: '#3b4f4a', callback: v => formatCount(v)}
                            },
                            y: {
                                stacked: true,
                                grid: {display: false},
                                ticks: {
                                    font: ctxTick => ({
                                        family: fontFamily,
                                        size: 12,
                                        weight: '600'
                                    }),
                                    color: '#182724',
                                    padding: 6
                                }
                            }
                        }
                    }
                });
                return;
            }

            const isAvg = viewMode === 'avg_day';
            const values = deltaRows.map(a => isAvg ? Math.round(a.avgPerDay * 10) / 10 : a.delta);
            const endLabels = deltaRows.map((a, idx) => ({
                text: isAvg
                    ? `${formatRate(a.avgPerDay)}  (${formatDelta(a.delta)} / ${a.daysSpan}天)`
                    : `${formatDelta(a.delta)}  ·  ${formatRate(a.avgPerDay)}`,
                color: values[idx] > 0 ? '#154738' : (values[idx] < 0 ? '#991b1b' : '#64748b'),
                negative: values[idx] < 0
            }));
            trendsChartInstance = new window.Chart(ctx, {
                type: 'bar',
                data: {
                    labels: yLabels,
                    datasets: [{
                        label: isAvg ? `${metricLabel}日均净增` : `${metricLabel}区间净增`,
                        data: values,
                        backgroundColor: values.map(v => v > 0 ? 'rgba(30, 98, 78, 0.86)' : (v < 0 ? 'rgba(185, 28, 28, 0.8)' : 'rgba(148, 163, 184, 0.65)')),
                        borderColor: values.map(v => v > 0 ? '#154738' : (v < 0 ? '#991b1b' : '#64748b')),
                        borderWidth: 1,
                        borderRadius: 6,
                        maxBarThickness: 30
                    }]
                },
                plugins: [createBarEndLabelPlugin(endLabels, fontFamily)],
                options: {
                    indexAxis: 'y',
                    responsive: true,
                    maintainAspectRatio: false,
                    layout: {padding: {right: isAvg ? 148 : 128}},
                    interaction: {mode: 'index', axis: 'y', intersect: false},
                    plugins: {
                        legend: {display: false},
                        tooltip: {
                            backgroundColor: 'rgba(24, 39, 36, 0.94)',
                            padding: 12,
                            titleFont: {family: fontFamily, size: 13, weight: '600'},
                            bodyFont: {family: fontFamily, size: 12},
                            callbacks: {
                                title: items => {
                                    if (!items.length) return '';
                                    const acc = deltaRows[items[0].dataIndex];
                                    return `${acc.name}（${shortDateLabel(acc.first_date)}→${shortDateLabel(acc.latest_date)} · ${acc.daysSpan}天）`;
                                },
                                label: ctxItem => {
                                    const acc = deltaRows[ctxItem.dataIndex];
                                    return [
                                        `总净增：${formatDelta(acc.delta)}`,
                                        `日均增速：${formatRate(acc.avgPerDay)}`,
                                        `起止累计：${formatCount(acc.first_value)} → ${formatCount(acc.latest_value)}`,
                                        `采样次数：${acc.observation_count} 次`
                                    ];
                                }
                            }
                        }
                    },
                    scales: {
                        x: {
                            beginAtZero: true,
                            grid: {color: 'rgba(200, 215, 205, 0.45)'},
                            ticks: {font: {family: fontFamily, size: 12}, color: '#3b4f4a', callback: v => isAvg ? `${formatCount(v)}/天` : formatCount(v)}
                        },
                        y: {
                            grid: {display: false},
                            ticks: {font: {family: fontFamily, size: 12, weight: '600'}, color: '#182724', padding: 6}
                        }
                    }
                }
            });
            return;
        }

        const labels = dates.map(shortDateLabel);
        const isLine = state.trends.chartType === 'line';
        const datasets = visibleAccounts.map((acc, i) => {
            const color = TREND_PALETTE[i % TREND_PALETTE.length];
            const values = dates.map(d => (d in acc.points ? acc.points[d] : null));
            const baseDs = {
                label: acc.platform === 'douyin' ? `${acc.name}（抖音）` : acc.name,
                data: values,
                borderColor: color,
                backgroundColor: isLine ? hexToRgba(color, 0.14) : hexToRgba(color, 0.82)
            };
            if (isLine) {
                return {
                    ...baseDs,
                    borderWidth: visibleAccounts.length <= 5 ? 3 : 2.25,
                    pointRadius: visibleAccounts.length <= 12 ? 4.5 : 3.2,
                    pointHoverRadius: 7,
                    pointBackgroundColor: '#ffffff',
                    pointBorderColor: color,
                    pointBorderWidth: 2,
                    spanGaps: true,
                    tension: 0.22,
                    fill: visibleAccounts.length === 1
                };
            }
            return {
                ...baseDs,
                borderWidth: 1,
                borderRadius: 4,
                maxBarThickness: 32
            };
        });

        trendsChartInstance = new window.Chart(ctx, {
            type: isLine ? 'line' : 'bar',
            data: {labels, datasets},
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {mode: 'index', intersect: false},
                plugins: {
                    legend: {
                        display: true,
                        position: 'bottom',
                        labels: {
                            usePointStyle: true,
                            pointStyle: isLine ? 'circle' : 'rectRounded',
                            boxWidth: 9,
                            padding: 14,
                            font: {family: fontFamily, size: 12},
                            color: '#182724'
                        }
                    },
                    tooltip: {
                        backgroundColor: 'rgba(24, 39, 36, 0.94)',
                        padding: 12,
                        titleFont: {family: fontFamily, size: 13, weight: '600'},
                        bodyFont: {family: fontFamily, size: 12},
                        itemSort: (a, b) => (b.parsed.y ?? -Infinity) - (a.parsed.y ?? -Infinity),
                        callbacks: {
                            title: items => items.length ? `日期：${dates[items[0].dataIndex] || items[0].label}` : '',
                            label: ctxItem => {
                                if (ctxItem.parsed.y == null) return null;
                                const acc = visibleAccounts[ctxItem.datasetIndex];
                                const curDate = dates[ctxItem.dataIndex];
                                const prevSeg = acc?.intervals?.find(s => s.to === curDate);
                                const stepText = prevSeg ? ` · 较${shortDateLabel(prevSeg.from)} ${formatDelta(prevSeg.delta)}` : '';
                                const deltaText = acc?.delta != null ? `（区间 ${formatDelta(acc.delta)}${stepText}）` : '';
                                return ` ${ctxItem.dataset.label}：${formatCount(ctxItem.parsed.y)} ${deltaText}`;
                            }
                        }
                    }
                },
                scales: {
                    x: {
                        grid: {display: false},
                        ticks: {font: {family: fontFamily, size: 12, weight: '600'}, color: '#3b4f4a'}
                    },
                    y: {
                        beginAtZero: true,
                        grid: {color: 'rgba(200, 215, 205, 0.45)'},
                        ticks: {font: {family: fontFamily, size: 12}, color: '#3b4f4a', callback: v => formatCount(v)}
                    }
                }
            }
        });
    }

    async function loadTrends(seq, signal) {
        const params = new URLSearchParams({metric: state.trends.metric});
        for (const categoryId of state.categoryIds) params.append('category_id', categoryId);
        if (state.platform) params.set('platform', state.platform);
        if (state.accountId) params.set('account_id', state.accountId);
        if (state.trends.startDate) params.set('start_date', state.trends.startDate);
        if (state.trends.endDate) params.set('end_date', state.trends.endDate);

        let data;
        let fallbackMode = false;
        try {
            data = await api(`/accounts/trends?${params}`, {signal});
        } catch (err) {
            if (err.status === 404) {
                fallbackMode = true;
                data = await fetchTrendsDataFallback(params, signal);
            } else {
                throw err;
            }
        }
        if (seq !== activeLoadSeq || state.tab !== 'trends') return;
        state.trends.data = data;
        state.trends.fallbackMode = fallbackMode;
        state.trends.selectedIds = null;
        renderTrendsView();
    }

    async function load() {
        activeLoadController?.abort();
        activeLoadController = new AbortController();
        const seq = ++activeLoadSeq;
        const tabAtStart = state.tab;
        const signal = activeLoadController.signal;

        if (tabAtStart !== 'trends') destroyTrendsChart();
        const isImportTab = tabAtStart === 'imports';
        const isMktTab = tabAtStart === 'marketplace';
        const isTrendsTab = tabAtStart === 'trends';
        $('filters-panel').hidden = isImportTab || isMktTab;
        $('marketplace-panel').hidden = !isMktTab;
        $('results-heading').hidden = isImportTab;

        if (!isImportTab) {
            const titles = {
                accounts: '账号概览',
                trends: '账号销量趋势大图',
                marketplace: state.mktSelectedTrack ? `选品广场 · ${state.mktSelectedTrack}` : '选品广场 · 全部图书',
                products: '商品动销榜',
                videos: '视频互动榜',
                candidates: '推荐候选',
                decisions: '我的标记'
            };
            $('results-title').textContent = titles[tabAtStart] || '浏览结果';
            $('results-subtitle').textContent = tabSubtitles[tabAtStart] || '';
            $('result-count').textContent = '读取中…';
            $('pagination').hidden = true;
            $('content').replaceChildren(renderLoadingSkeleton(isMktTab ? 6 : (isTrendsTab ? 2 : 4)));
        }

        try {
            if (isImportTab) {
                imports(seq, signal);
            } else if (isMktTab) {
                await loadMarketplaceList(seq, tabAtStart, signal);
            } else if (isTrendsTab) {
                await loadTrends(seq, signal);
            } else {
                state.size = 20;
                await list(seq, tabAtStart, signal);
            }
        } catch (error) {
            if (error.name === 'AbortError' || seq !== activeLoadSeq) return;
            $('result-count').textContent = '';
            $('content').replaceChildren(renderErrorBox(error.message, load));
            $('pagination').hidden = true;
        }
    }

    $('tabs').addEventListener('click', event => {
        const target = event.target.closest('button[data-tab]');
        if (!target) return;
        switchTab(target.dataset.tab);
    });

    $('mkt-search-btn')?.addEventListener('click', () => { state.page = 1; load(); });
    $('mkt-q')?.addEventListener('keydown', e => { if (e.key === 'Enter') { state.page = 1; load(); } });

    for (const id of ['mkt-min-comm', 'mkt-max-comm', 'mkt-min-comm-yuan', 'mkt-min-sales', 'mkt-min-price', 'mkt-max-price', 'mkt-min-good']) {
        $(id)?.addEventListener('input', syncMktNumericBadge);
        $(id)?.addEventListener('keydown', e => { if (e.key === 'Enter') { state.page = 1; load(); } });
    }

    $('mkt-toggle-advanced')?.addEventListener('click', () => {
        state.mktAdvancedOpen = !state.mktAdvancedOpen;
        $('mkt-numeric-panel').hidden = !state.mktAdvancedOpen;
        $('mkt-toggle-advanced').setAttribute('aria-expanded', String(state.mktAdvancedOpen));
    });

    for (const id of ['mkt-status', 'mkt-sort', 'mkt-exclude-k12', 'mkt-exclude-warnings']) {
        $(id)?.addEventListener('change', () => { state.page = 1; load(); });
    }

    $('marketplace-panel')?.addEventListener('click', event => {
        const btn = event.target.closest('button[data-preset]');
        if (!btn) return;
        const preset = btn.dataset.preset;
        for (const el of $('marketplace-panel').querySelectorAll('.preset-chip')) {
            el.classList.toggle('active', el === btn && preset !== 'reset');
        }
        if (preset === 'clean-high') {
            state.mktSelectedTrack = '';
            $('mkt-min-comm').value = '20';
            $('mkt-max-comm').value = '';
            $('mkt-min-comm-yuan').value = '8';
            $('mkt-min-good').value = '94';
            $('mkt-exclude-k12').checked = true;
            $('mkt-exclude-warnings').checked = true;
            $('mkt-sort').value = 'potential';
        } else if (preset === 'health-high') {
            state.mktSelectedTrack = '养生中医';
            $('mkt-min-comm').value = '20';
            $('mkt-max-comm').value = '';
            $('mkt-min-comm-yuan').value = '';
            $('mkt-min-good').value = '94';
            $('mkt-exclude-k12').checked = true;
            $('mkt-exclude-warnings').checked = true;
            $('mkt-sort').value = 'potential';
        } else if (preset === 'ultra-high') {
            state.mktSelectedTrack = '';
            $('mkt-min-comm').value = '40';
            $('mkt-max-comm').value = '';
            $('mkt-min-comm-yuan').value = '15';
            $('mkt-min-good').value = '94';
            $('mkt-exclude-k12').checked = true;
            $('mkt-exclude-warnings').checked = true;
            $('mkt-sort').value = 'commission_yuan_desc';
        } else if (preset === 'reset') {
            state.mktSelectedTrack = '';
            for (const id of ['mkt-q', 'mkt-min-comm', 'mkt-max-comm', 'mkt-min-comm-yuan', 'mkt-min-sales', 'mkt-min-price', 'mkt-max-price', 'mkt-min-good']) $(id).value = '';
            $('mkt-exclude-k12').checked = false;
            $('mkt-exclude-warnings').checked = false;
            $('mkt-status').value = 'active';
            $('mkt-sort').value = 'potential';
        }
        syncMktNumericBadge();
        state.page = 1;
        renderMktTracks();
        load();
    });

    $('load').addEventListener('click', () => { state.page = 1; load(); });
    $('reset-filters').addEventListener('click', resetStandardFilters);
    $('account-filter').addEventListener('change', () => {
        state.accountId = $('account-filter').value;
        state.page = 1;
        syncResetButtonVisibility();
        load();
    });
    if ($('platform-filter')) {
        $('platform-filter').addEventListener('change', () => {
            state.platform = $('platform-filter').value;
            state.page = 1;
            syncResetButtonVisibility();
            load();
        });
    }
    $('business-date').addEventListener('change', () => {
        if (['products', 'videos', 'candidates'].includes(state.tab)) {
            state.page = 1;
            load();
        }
    });
    $('scope').addEventListener('change', () => {
        if (state.tab === 'products') { state.page = 1; load(); }
    });
    $('decision-filter').addEventListener('change', () => {
        if (['candidates', 'decisions'].includes(state.tab)) { state.page = 1; load(); }
    });

    $('category-toggle').addEventListener('click', () => setCategoryMenu($('category-menu').hidden));
    $('category-search').addEventListener('input', renderCategoryOptions);
    $('category-search').addEventListener('keydown', e => {
        if (e.key === 'Escape') { setCategoryMenu(false); $('category-toggle').focus(); }
    });
    $('category-clear').addEventListener('click', () => {
        state.categoryIds.clear();
        $('category-options').querySelectorAll('input[type="checkbox"]').forEach(checkbox => { checkbox.checked = false; });
        state.page = 1;
        renderCategorySelection();
        syncResetButtonVisibility();
        load();
    });

    document.addEventListener('click', event => {
        if (!$('category-filter').contains(event.target)) setCategoryMenu(false);
    });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !$('category-menu').hidden) {
            setCategoryMenu(false);
            $('category-toggle').focus();
        }
    });

    $('refresh').addEventListener('click', async () => {
        const refreshBtn = $('refresh');
        refreshBtn.disabled = true;
        refreshBtn.classList.add('is-spinning');
        try {
            await summary();
            await loadCategories();
            if (state.tab === 'marketplace') await loadMarketplaceFilters();
            await load();
            message('数据已刷新', 'success');
        } catch (error) {
            message(error.message, 'error');
        } finally {
            refreshBtn.disabled = false;
            refreshBtn.classList.remove('is-spinning');
        }
    });

    $('prev').addEventListener('click', () => { if (state.page > 1) { state.page--; load(); } });
    $('next').addEventListener('click', () => { if (state.page * state.size < state.total) { state.page++; load(); } });
    $('close-detail').addEventListener('click', () => $('detail').close());
    $('detail').addEventListener('click', event => {
        if (event.target === $('detail')) $('detail').close();
    });

    (async () => {
        syncTabFilterVisibility();
        syncMktNumericBadge();
        try {
            await window.pageAccessGuard;
            let user = null;
            try { user = JSON.parse(localStorage.getItem('user_info') || 'null'); } catch (_) { /* Invalid cached identity grants no admin controls. */ }
            state.isAdmin = user?.is_admin === true;
            if (state.isAdmin) document.querySelector('[data-tab="imports"]').hidden = false;
            await Promise.all([summary(), loadCategories()]);
            await load();
        } catch (error) {
            message(error.message, 'error');
            $('content').replaceChildren(renderErrorBox(error.message, async () => {
                message('');
                try {
                    await Promise.all([summary(), loadCategories()]);
                    await load();
                } catch (err) {
                    message(err.message, 'error');
                }
            }));
        }
    })();
})();
