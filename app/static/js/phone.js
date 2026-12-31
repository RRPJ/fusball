    const slots = ['red_offense', 'red_defense', 'blue_offense', 'blue_defense'];
    const stepButtons = [null, document.getElementById('stepBtn1'), document.getElementById('stepBtn2'), document.getElementById('stepBtn3'), document.getElementById('stepBtn4')];
    const stepSections = [null, document.getElementById('step1'), document.getElementById('step2'), document.getElementById('step3'), document.getElementById('step4')];
    const leaderboardSection = document.getElementById('leaderboardSection');
    const adminMatchesSection = document.getElementById('adminMatchesSection');
    const matchEntryNavBtn = document.getElementById('matchEntryNavBtn');
    const adminNavBtn = document.getElementById('adminNavBtn');
    const tournamentNavBtn = document.getElementById('tournamentNavBtn');
    const tournamentsSection = document.getElementById('tournamentsSection');
    const appContent = document.getElementById('appContent');
    const stickyBar = document.getElementById('stickyBar');
    const slotToElement = {
      red_offense: document.getElementById('slotRedOff'),
      red_defense: document.getElementById('slotRedDef'),
      blue_offense: document.getElementById('slotBlueOff'),
      blue_defense: document.getElementById('slotBlueDef'),
    };
    const slotToValue = {
      red_offense: document.getElementById('valRedOff'),
      red_defense: document.getElementById('valRedDef'),
      blue_offense: document.getElementById('valBlueOff'),
      blue_defense: document.getElementById('valBlueDef'),
    };

    const state = {
      bootedAt: Date.now(),
      step: 1,
      mode: 'singles',
      activeSlot: 'red_offense',
      leaderboardSort: 'total',
      leaderboardFilter: 'all',
      leaderboardSystem: 'trueskill',
      leaderboardItems: [],
      leaderboardItemsSystem: 'trueskill',
      leaderboardItemsScope: 'all',
      playerStats: null,
      playerStatsScope: null,
      playerStatsSystem: null,
      expandedPlayer: null,
      h2hOpen: false,
      isSubmitting: false,
      offline: false,
      readPinPromptPromise: null,
      healthTimerId: null,
      freshnessTimerId: null,
      inFlightGetControllers: new Set(),
      requestState: {},
      leaderboardSource: 'server',
      leaderboardCacheAt: null,
      leaderboardRequestVersion: 0,
      statsRequestVersion: 0,
      lastOnlineAt: null,
      lastOfflineAt: null,
      offlineReason: '',
      players: [],
      activePlayers: [],
      matchCounts: null,
      presenceRequestVersion: 0,
      adminTab: 'matches',
      adminMatches: [],
      adminPlayers: [],
      adminDeletePreview: null,
      isAdmin: false,
      latestOdds: null,
      currentQuipKey: null,
      currentQuipText: null,
      currentQuipCategory: null,
      lastQuipIndexByCategory: {},
      lineupVersion: 0,
      selected: {
        red_offense: null,
        red_defense: null,
        blue_offense: null,
        blue_defense: null,
      },
      score1: null,
      score2: null,
    };

    const READ_PIN_STORAGE_KEY = 'fusball_read_pin';
    const WRITE_PIN_STORAGE_KEY = 'fusball_write_pin';
    const LEGACY_TOKEN_STORAGE_KEY = 'fusball_token';
  const LEADERBOARD_CACHE_STORAGE_KEY = 'fusball_leaderboard_snapshot';

    const QUIPS_BY_CATEGORY = {
      expected_blowout: [
        'Called it. That one came with a warranty.',
        'Spreadsheet said easy and spreadsheet never lies.',
        'Pre-match forecast: pain. Outcome: accurate.',
        'That was not a match, that was a tutorial.',
        'Odds said cruise control and you set autopilot.',
        'Big favorite energy, fully delivered.',
        'You promised fireworks and brought a flamethrower.',
        'That scoreline was signed in advance.',
        'Expected business completed with zero drama.',
        'They queued confidence and shipped dominance.',
      ],
      expected_close_win: [
        'Favorite got the job done, just with extra paperwork.',
        'Predicted edge, sweaty execution.',
        'You won, but the stress meter also won.',
        'Expected W, unexpected cardio session.',
        'Victory arrived exactly on schedule, barely.',
        'That was a controlled burn, mostly controlled.',
        'Odds were right by a hairline margin.',
        'Close call, clean brag rights.',
        'You edged it. Style points pending review.',
        'Win confirmed, blood pressure not confirmed.',
      ],
      upset_win: [
        'Underdog just sent the rankings a breakup text.',
        'Prediction model is filing a formal complaint.',
        'That was theft in broad daylight and on camera.',
        'Upset served hot and with extra spice.',
        'You ignored the odds and wrote your own patch notes.',
        'Favorite status revoked effective immediately.',
        'That scoreboard just heckled the pre-game math.',
        'Underdog mode activated, chaos mode completed.',
        'The script was wrong and you made sure it knew.',
        'Odds got cooked and plated.',
      ],
      nail_biter: [
        'One ball either way and history changes.',
        'That finish was held together by nerves and denial.',
        'Clutch meter just exploded.',
        'Photo finish energy. No survivors.',
        'That was not clean, but it was legendary.',
        'Five-four: the universal language of panic.',
        'Everyone lost years off their lifespan there.',
        'You did not win calmly and that is okay.',
        'Last-ball drama sponsored by pure stubbornness.',
        'Nail-biter certified. Hands still shaking.',
      ],
      total_stomp: [
        'Mercy rule vibes without the mercy.',
        'That scoreline should come with parental guidance.',
        'Clean sweep, zero crumbs left.',
        'You speedran that lobby.',
        'They queued for a game and got a lecture instead.',
        'That was domination with subtitles.',
        'No comeback arc, only credits.',
        'Brutal efficiency and a tiny bit of disrespect.',
        'One side played foosball, the other took notes.',
        'That was an uninstall-level result.',
      ],
      even_match_outcome: [
        'Even odds, uneven confidence by the end.',
        'Coin flip matchup, loaded dice finish.',
        'Fifty-fifty on paper, spicy in practice.',
        'Balanced start, unbalanced bragging rights.',
        'That matchup was level until somebody snapped.',
        'Perfectly even pre-game, perfectly loud post-game.',
        'Model said toss-up, table said throwdown.',
        'Equal ratings, unequal celebrations.',
        'That was parity with extra attitude.',
        'Even matchup resolved by pure audacity.',
      ],
    };

    function formatElapsed(startedAt) {
      if (!startedAt) {
        return '';
      }
      const elapsedMs = Math.max(1000, Date.now() - startedAt);
      if (elapsedMs < 60000) {
        return `${Math.ceil(elapsedMs / 1000)}s`;
      }
      if (elapsedMs < 3600000) {
        return `${Math.ceil(elapsedMs / 60000)}m`;
      }
      return `${Math.ceil(elapsedMs / 3600000)}h`;
    }

    function formatAge(timestampMs) {
      if (!timestampMs) {
        return 'unknown';
      }
      const ageMs = Math.max(0, Date.now() - timestampMs);
      if (ageMs < 60000) {
        return 'just now';
      }
      if (ageMs < 3600000) {
        return `${Math.floor(ageMs / 60000)}m ago`;
      }
      if (ageMs < 86400000) {
        return `${Math.floor(ageMs / 3600000)}h ago`;
      }
      return `${Math.floor(ageMs / 86400000)}d ago`;
    }

    function ensureRequestMeta(key) {
      if (!state.requestState[key]) {
        state.requestState[key] = {
          label: key,
          inFlightAt: null,
          lastSuccessAt: null,
          lastFailureAt: null,
          lastError: '',
        };
      }
      return state.requestState[key];
    }

    function renderOfflineBanner() {
      const banner = document.getElementById('offlineBanner');
      if (!banner) {
        return;
      }
      if (!state.offline) {
        banner.style.display = 'none';
        return;
      }
      banner.style.display = 'block';
      if (state.leaderboardSystem === 'elo' && !state.leaderboardCacheAt) {
        banner.textContent = `${state.offlineReason || 'API offline.'} Elo leaderboard unavailable; no compatible snapshot.`;
        return;
      }
      const cacheText = state.leaderboardCacheAt
        ? ` Cached leaderboard age: ${formatAge(state.leaderboardCacheAt)}.`
        : ' Cached leaderboard age is unknown.';
      banner.textContent = `${state.offlineReason || 'API offline.'} Showing leaderboard snapshot only.${cacheText}`;
    }

    function renderLeaderboardFreshness() {
      const node = document.getElementById('leaderboardFreshness');
      if (!node) {
        return;
      }
      const meta = ensureRequestMeta('leaderboard');
      const scopeLabel = state.leaderboardFilter === 'this_month'
        ? 'this month'
        : state.leaderboardFilter === 'this_quarter'
          ? 'this quarter'
        : state.leaderboardFilter === 'this_week'
          ? 'this week'
          : 'all-time';
      if (meta.inFlightAt) {
        node.textContent = `Fetching ${scopeLabel} standings... ${formatElapsed(meta.inFlightAt)} elapsed.`;
        return;
      }
      if (state.leaderboardSource === 'cache' && state.leaderboardItems.some(row => typeof row.player_id !== 'string')) {
        node.textContent = 'Older snapshot: player identities unverified. Stats and profiles may be incorrect for similarly named players. Refresh standings when online.';
        return;
      }
      if (state.offline) {
        if (state.leaderboardCacheAt) {
          node.textContent = `Snapshot mode. Showing cached leaderboard from ${formatAge(state.leaderboardCacheAt)} until the API is reachable again.`;
        } else if (state.leaderboardSystem === 'elo') {
          node.textContent = 'Elo leaderboard unavailable; no compatible snapshot.';
        } else {
          node.textContent = 'Snapshot mode. No cache age is available yet.';
        }
        return;
      }
      if (meta.lastSuccessAt) {
        const sourceText = state.leaderboardSource === 'server' ? 'from page load' : 'from the live API';
        node.textContent = `Live standings. Updated ${formatAge(meta.lastSuccessAt)} ${sourceText}.`;
        return;
      }
      node.textContent = 'Waiting for the first live leaderboard refresh.';
    }

    function renderLiveStatus() {
      const chip = document.getElementById('liveStatusChip');
      const age = document.getElementById('liveStatusAge');
      const detail = document.getElementById('liveStatusDetail');
      if (!chip || !age || !detail) {
        return;
      }

      const activeRequests = Object.values(state.requestState).filter((meta) => meta.inFlightAt && meta.showInLiveStatus !== false);
      if (activeRequests.length) {
        const current = activeRequests.sort((left, right) => left.inFlightAt - right.inFlightAt)[0];
        const extraCount = activeRequests.length - 1;
        chip.textContent = `Fetching ${current.label}${extraCount > 0 ? ` +${extraCount}` : ''}`;
        chip.className = 'status-chip fetching';
        age.textContent = `In progress for ${formatElapsed(current.inFlightAt)}.`;
        detail.textContent = 'Requests are active. The page will stamp each panel when fresh data lands.';
        return;
      }

      if (state.offline) {
        chip.textContent = 'Snapshot mode';
        chip.className = 'status-chip bad';
        age.textContent = state.lastOfflineAt
          ? `Lost connection ${formatAge(state.lastOfflineAt)}.`
          : 'Connection unavailable.';
        detail.textContent = state.leaderboardCacheAt
          ? `Showing cached leaderboard from ${formatAge(state.leaderboardCacheAt)}. Match entry stays disabled while offline.`
          : 'Match entry stays disabled while offline. No cached leaderboard timestamp is available.';
        return;
      }

      const leaderboardMeta = ensureRequestMeta('leaderboard');
      const presenceMeta = ensureRequestMeta('presence');
      chip.textContent = 'Live';
      chip.className = 'status-chip ok';
      age.textContent = leaderboardMeta.lastSuccessAt
        ? `Leaderboard updated ${formatAge(leaderboardMeta.lastSuccessAt)}.`
        : 'Waiting for the first leaderboard refresh.';
      if (presenceMeta.lastSuccessAt) {
        detail.textContent = `Presence updated ${formatAge(presenceMeta.lastSuccessAt)}. Writes are available.`;
      } else if (state.lastOnlineAt) {
        detail.textContent = `Connection healthy since ${formatAge(state.lastOnlineAt)}. Waiting for present-player data.`;
      } else {
        detail.textContent = 'Connection healthy. Waiting for live data.';
      }
    }

    function beginTrackedRequest(key, label) {
      const meta = ensureRequestMeta(key);
      meta.label = label || meta.label;
      meta.inFlightAt = Date.now();
      meta.lastError = '';
      meta.showInLiveStatus = key !== 'players';
      renderPresenceStatus();
      renderOddsStatus();
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function completeTrackedRequest(key) {
      const meta = ensureRequestMeta(key);
      meta.inFlightAt = null;
      meta.lastSuccessAt = Date.now();
      renderPresenceStatus();
      renderOddsStatus();
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function failTrackedRequest(key, errorMessage) {
      const meta = ensureRequestMeta(key);
      meta.inFlightAt = null;
      meta.lastFailureAt = Date.now();
      meta.lastError = errorMessage || 'Request failed.';
      renderPresenceStatus();
      renderOddsStatus();
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function startFreshnessTicker() {
      if (state.freshnessTimerId) {
        window.clearInterval(state.freshnessTimerId);
      }
      renderOfflineBanner();
      renderLeaderboardFreshness();
      renderLiveStatus();
      state.freshnessTimerId = window.setInterval(() => {
        renderOfflineBanner();
        renderLeaderboardFreshness();
        renderLiveStatus();
        renderPresenceStatus();
        renderOddsStatus();
      }, 1000);
    }

    function seedInitialFreshness() {
      const leaderboardMeta = ensureRequestMeta('leaderboard');
      leaderboardMeta.label = 'leaderboard';
      leaderboardMeta.lastSuccessAt = state.bootedAt;
      state.lastOnlineAt = state.bootedAt;
      renderOfflineBanner();
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function setStatus(text, type = '') {
      const node = document.getElementById('statusText');
      if (!node) return;
      node.textContent = text;
      node.className = 'status' + (type ? ' ' + type : '');
    }

    function setAddPlayerStatus(text, type = '') {
      const node = document.getElementById('addPlayerStatus');
      node.textContent = text;
      node.className = 'status' + (type ? ' ' + type : '');
    }

    function cacheLeaderboard(items, system = state.leaderboardSystem) {
      const needsStats = ['form', 'streak', 'improved'].includes(state.leaderboardSort);
      if (state.leaderboardItemsSystem !== system ||
          state.leaderboardItemsScope !== (system === 'elo' ? 'all' : state.leaderboardFilter) ||
          (needsStats && (!state.playerStats || state.playerStatsScope !== state.leaderboardFilter ||
            state.playerStatsSystem !== system))) return;
      try {
        const entry = {
          items: items || [],
          cachedAt: new Date().toISOString(),
          scope: state.leaderboardFilter,
          system,
          qualificationVersion: 1,
          metric: state.leaderboardSort,
          stats: needsStats ? state.playerStats : null,
        };
        let existing = {};
        try {
          const parsed = JSON.parse(localStorage.getItem(LEADERBOARD_CACHE_STORAGE_KEY));
          if (parsed && parsed.bySystem && typeof parsed.bySystem === 'object') {
            existing = parsed.bySystem;
          } else if (parsed && Array.isArray(parsed.items)) {
            const legacySystem = parsed.system || 'trueskill';
            existing[legacySystem] = { ...parsed, system: legacySystem };
          }
        } catch {
          // Ignore malformed legacy cache data.
        }
        localStorage.setItem(
          LEADERBOARD_CACHE_STORAGE_KEY,
          JSON.stringify({ bySystem: { ...existing, [system]: entry } }),
        );
        state.leaderboardCacheAt = Date.parse(entry.cachedAt);
      } catch {
        // Ignore storage failures on private mode/storage-restricted browsers.
      }
      renderOfflineBanner();
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function readCachedLeaderboard(system = state.leaderboardSystem) {
      const empty = { items: [], cachedAt: null, scope: null, system };
      try {
        const raw = localStorage.getItem(LEADERBOARD_CACHE_STORAGE_KEY);
        if (!raw) return empty;
        const parsed = JSON.parse(raw);
        if (parsed && parsed.bySystem && typeof parsed.bySystem === 'object') {
          const entry = parsed.bySystem[system];
          if (entry && Array.isArray(entry.items) && (system !== 'elo' || entry.qualificationVersion === 1)) {
            return {
              items: entry.items,
              cachedAt: entry.cachedAt || null,
              scope: entry.scope || null,
              system,
              metric: entry.metric || null,
              stats: entry.stats || null,
            };
          }
          return empty;
        }
        if (Array.isArray(parsed)) {
          return system === 'trueskill'
            ? { items: parsed, cachedAt: null, scope: null, system: 'trueskill' }
            : empty;
        }
        if (parsed && Array.isArray(parsed.items)) {
          const entrySystem = parsed.system || 'trueskill';
          if (entrySystem !== system || system === 'elo') return empty;
          return {
            items: parsed.items,
            cachedAt: parsed.cachedAt || null,
            scope: parsed.scope || null,
            system: entrySystem,
          };
        }
        return empty;
      } catch {
        return empty;
      }
    }

    function restoreLeaderboardSnapshot(cached) {
      if (cached.metric && cached.scope) {
        setLeaderboardFilter(cached.scope);
        state.playerStats = cached.stats;
        state.playerStatsScope = cached.scope;
        state.playerStatsSystem = cached.system;
        setLeaderboardSort(cached.metric);
      }
      state.leaderboardItemsScope = cached.system === 'elo' ? 'all' : cached.scope;
      state.leaderboardSource = 'cache';
      state.leaderboardItemsSystem = cached.system;
      renderLeaderboard(cached.items);
      if (cached.system === 'elo' && !cached.cachedAt) {
        document.getElementById('leaderboardBody').innerHTML =
          "<tr><td colspan='3'>Leaderboard unavailable; no compatible snapshot.</td></tr>";
      }
    }

    const DEFAULT_OFFLINE_REASON = 'API offline.';
    const HEALTH_OFFLINE_REASONS = {
      schema_incompatible:
        'API unavailable (schema_incompatible): database migrations or schema update required.',
      database_unavailable:
        'API unavailable (database_unavailable): database is unreachable.',
      data_directory_unavailable:
        'API unavailable (data_directory_unavailable): local data directory is unavailable.',
      store_unavailable:
        'API unavailable (store_unavailable): storage backend is unavailable.',
    };

    function formatHealthOfflineReason(reason) {
      if (
        typeof reason === 'string' &&
        Object.prototype.hasOwnProperty.call(HEALTH_OFFLINE_REASONS, reason)
      ) {
        return HEALTH_OFFLINE_REASONS[reason];
      }
      return DEFAULT_OFFLINE_REASON;
    }

    function setOfflineMode(reason = DEFAULT_OFFLINE_REASON, options = {}) {
      const nextReason =
        typeof reason === 'string' && reason.trim()
          ? reason.trim()
          : DEFAULT_OFFLINE_REASON;
      if (state.offline) {
        const shouldUpdate =
          nextReason !== state.offlineReason &&
          (nextReason !== DEFAULT_OFFLINE_REASON || !!options.forceUpdate);
        if (shouldUpdate) {
          state.offlineReason = nextReason;
          renderOfflineBanner();
          setStatus(`${nextReason} Match entry is disabled.`, 'bad');
        } else if (options.forceUpdate) {
          setStatus(`${state.offlineReason || DEFAULT_OFFLINE_REASON} Match entry is disabled.`, 'bad');
        }
        return;
      }
      state.offline = true;
      state.offlineReason = nextReason;
      state.lastOfflineAt = Date.now();
      state.lineupVersion += 1;
      tournamentPanel.invalidate();
      abortInFlightGets();
      document.body.classList.add('offline');
      leaderboardSection.classList.add('active');
      const cached = readCachedLeaderboard(state.leaderboardSystem);
      state.leaderboardCacheAt = cached.cachedAt ? Date.parse(cached.cachedAt) : null;
      if (cached.items.length || state.leaderboardItemsSystem !== state.leaderboardSystem ||
          state.leaderboardSystem === 'elo') {
        restoreLeaderboardSnapshot(cached);
      }
      renderOfflineBanner();
      setStatus(`${nextReason} Match entry is disabled.`, 'bad');
      renderPresenceStatus();
      renderOddsStatus();
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function clearOfflineMode() {
      state.lastOnlineAt = Date.now();
      if (!state.offline) {
        renderLiveStatus();
        return;
      }
      state.offline = false;
      state.offlineReason = '';
      document.body.classList.remove('offline');
      leaderboardSection.classList.toggle(
        'active', state.step === 1 && !tournamentsSection.classList.contains('active')
      );
      renderOfflineBanner();
      setStatus('API online again.', 'ok');
      renderPresenceStatus();
      renderOddsStatus();
      renderLeaderboardFreshness();
      renderLiveStatus();
      if (tournamentsSection.classList.contains('active')) tournamentPanel.open();
    }

    function abortInFlightGets() {
      for (const controller of state.inFlightGetControllers) {
        controller.abort();
      }
      state.inFlightGetControllers.clear();
    }

    function startHealthMonitor() {
      if (state.healthTimerId) {
        window.clearInterval(state.healthTimerId);
      }

      const check = async () => {
        try {
          const response = await apiFetch('/api/health', {
            allowOffline: true,
            skipAutoOffline: true,
            timeoutMs: 1200,
          });
          if (response.ok) {
            clearOfflineMode();
            return;
          }
          let reason = DEFAULT_OFFLINE_REASON;
          try {
            const payload = await response.json();
            reason = formatHealthOfflineReason(payload && payload.reason);
          } catch {
            reason = DEFAULT_OFFLINE_REASON;
          }
          setOfflineMode(reason, { forceUpdate: true });
        } catch {
          setOfflineMode(DEFAULT_OFFLINE_REASON, { forceUpdate: true });
        }
      };

      check();
      state.healthTimerId = window.setInterval(check, 5000);
    }

    function getStoredReadPin() {
      return (sessionStorage.getItem(READ_PIN_STORAGE_KEY) || '').trim();
    }

    function getStoredWritePin() {
      return (sessionStorage.getItem(WRITE_PIN_STORAGE_KEY) || sessionStorage.getItem(LEGACY_TOKEN_STORAGE_KEY) || '').trim();
    }

    function persistReadPin(pin) {
      const value = (pin || '').trim();
      if (value) {
        sessionStorage.setItem(READ_PIN_STORAGE_KEY, value);
      } else {
        sessionStorage.removeItem(READ_PIN_STORAGE_KEY);
      }
    }

    function persistWritePin(pin) {
      const value = (pin || '').trim();
      if (value) {
        sessionStorage.setItem(WRITE_PIN_STORAGE_KEY, value);
        // Keep legacy key in sync for backward-compatible local runs.
        sessionStorage.setItem(LEGACY_TOKEN_STORAGE_KEY, value);
      } else {
        sessionStorage.removeItem(WRITE_PIN_STORAGE_KEY);
        sessionStorage.removeItem(LEGACY_TOKEN_STORAGE_KEY);
      }
    }

    function setReadPinInputValue(pin) {
      const input = document.getElementById('readPin');
      if (input) {
        input.value = pin;
      }
    }

    function setWritePinInputValue(pin) {
      const input = document.getElementById('writePin');
      if (input) {
        input.value = pin;
      }
    }

    function clearStoredReadPin() {
      persistReadPin('');
      setReadPinInputValue('');
    }

    function clearStoredWritePin() {
      persistWritePin('');
      setWritePinInputValue('');
    }

    function promptForReadPin(promptMessage = 'Enter read PIN', forcePrompt = false) {
      if (state.readPinPromptPromise) {
        return state.readPinPromptPromise;
      }

      state.readPinPromptPromise = Promise.resolve().then(() => {
        const existing = getStoredReadPin();
        if (existing && !forcePrompt) {
          return existing;
        }

        const entered = (window.prompt(promptMessage) || '').trim();
        if (!entered) {
          return '';
        }
        persistReadPin(entered);
        setReadPinInputValue(entered);
        return entered;
      }).finally(() => {
        state.readPinPromptPromise = null;
      });

      return state.readPinPromptPromise;
    }

    function promptForWritePin(promptMessage = 'Enter writer PIN', forcePrompt = false) {
      let writePin = '';
      const input = document.getElementById('writePin');
      if (!forcePrompt && input) {
        writePin = (input.value || '').trim();
      }
      if (writePin) {
        persistWritePin(writePin);
        return writePin;
      }

      writePin = forcePrompt ? '' : getStoredWritePin();
      if (writePin) {
        setWritePinInputValue(writePin);
        return writePin;
      }

      const entered = (window.prompt(promptMessage) || '').trim();
      if (!entered) {
        return '';
      }
      persistWritePin(entered);
      setWritePinInputValue(entered);
      return entered;
    }

    function ensureWritePin() {
      return promptForWritePin('Enter writer PIN');
    }

    async function retryReadAuth(url, options, suppliedReadPin, suppliedWritePin) {
      if (suppliedReadPin) {
        clearStoredReadPin();
        const enteredReadPin = await promptForReadPin('Incorrect read PIN. Enter read PIN.', true);
        if (enteredReadPin) {
          return apiFetch(url, { ...options, __authRetry: true, __trackingActive: true });
        }
        return null;
      }

      if (suppliedWritePin) {
        clearStoredWritePin();
        const enteredWritePin = promptForWritePin('Incorrect writer PIN. Enter writer PIN.', true);
        if (enteredWritePin) {
          return apiFetch(url, { ...options, __authRetry: true, __trackingActive: true });
        }
        return null;
      }

      const enteredReadPin = await promptForReadPin('Enter read PIN', true);
      if (enteredReadPin) {
        return apiFetch(url, { ...options, __authRetry: true, __trackingActive: true });
      }
      return null;
    }

    function retryWriteAuth(url, options, suppliedWritePin) {
      const promptMessage = suppliedWritePin
        ? 'Incorrect writer PIN. Enter writer PIN.'
        : 'Enter writer PIN';
      if (suppliedWritePin) {
        clearStoredWritePin();
      }
      const enteredWritePin = promptForWritePin(promptMessage, true);
      if (enteredWritePin) {
        return apiFetch(url, { ...options, __authRetry: true, __trackingActive: true });
      }
      return null;
    }

    async function apiFetch(url, options = {}) {
      const method = (options.method || 'GET').toUpperCase();
      const { writeAccess = method !== 'GET', ...fetchOptions } = options;
      if (state.offline && !options.allowOffline) {
        throw new Error('API offline.');
      }

      const trackKey = options.trackKey || '';
      const startedTracking = !!trackKey && !options.__trackingActive;
      if (startedTracking) {
        beginTrackedRequest(trackKey, options.trackLabel || trackKey);
      }

      const headers = new Headers(options.headers || {});
      const managedToken = window.Clerk && Clerk.session
        ? await Clerk.session.getToken()
        : '';
      if (managedToken) {
        headers.set('Authorization', `Bearer ${managedToken}`);
      }
      const readPin = getStoredReadPin();
      const writePin = getStoredWritePin();
      const suppliedReadPin = !!readPin;
      const suppliedWritePin = !!writePin;
      if (readPin) {
        headers.set('X-Read-Pin', readPin);
      }
      if (writePin) {
        headers.set('X-Write-Pin', writePin);
        headers.set('X-Operator-Token', writePin);
      }

      const timeoutMs = typeof options.timeoutMs === 'number'
        ? options.timeoutMs
        : (method === 'GET' ? 2200 : 5000);
      const controller = new AbortController();
      const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
      const trackInFlightGet = method === 'GET' && !options.allowOffline;
      if (trackInFlightGet) {
        state.inFlightGetControllers.add(controller);
      }

      let trackOutcome = 'pending';

      try {
        const response = await fetch(url, {
          ...fetchOptions,
          headers,
          signal: controller.signal,
          cache: method === 'GET' ? 'no-store' : options.cache,
        });
        const authRetry = !!options.__authRetry;
        if (AUTH_MODE !== 'clerk' && !managedToken && !authRetry && response.status === 401 && !writeAccess && !options.allowOffline) {
          const retried = await retryReadAuth(url, options, suppliedReadPin, suppliedWritePin);
          if (retried) {
            trackOutcome = 'success';
            return retried;
          }
        }
        if (AUTH_MODE !== 'clerk' && !managedToken && !authRetry && (response.status === 401 || response.status === 403) && writeAccess) {
          const retried = retryWriteAuth(url, options, suppliedWritePin);
          if (retried) {
            trackOutcome = 'success';
            return await retried;
          }
        }
        if (response.status === 503 && !options.skipAutoOffline) {
          setOfflineMode(DEFAULT_OFFLINE_REASON);
        }
        trackOutcome = 'success';
        return response;
      } catch (error) {
        trackOutcome = 'error';
        if (startedTracking) {
          failTrackedRequest(trackKey, error && error.message ? error.message : 'Request failed.');
        }
        if (error && error.name === 'AbortError') {
          if (state.offline && !options.allowOffline) {
            throw new Error(DEFAULT_OFFLINE_REASON, { cause: error });
          }
          throw new Error('Request timed out.', { cause: error });
        }
        if (!options.skipAutoOffline) {
          setOfflineMode(DEFAULT_OFFLINE_REASON);
        }
        throw new Error(DEFAULT_OFFLINE_REASON, { cause: error });
      } finally {
        window.clearTimeout(timeoutId);
        if (trackInFlightGet) {
          state.inFlightGetControllers.delete(controller);
        }
        if (startedTracking && trackOutcome === 'success') {
          completeTrackedRequest(trackKey);
        }
      }
    }

    function setMode(mode) {
      if (state.offline) {
        setStatus('API offline. Leaderboard cache only.', 'bad');
        return;
      }
      if (mode !== state.mode) {
        state.lineupVersion += 1;
      }
      state.mode = mode;
      document.getElementById('modeSingles').classList.toggle('active', mode === 'singles');
      document.getElementById('modeDoubles').classList.toggle('active', mode === 'doubles');
      slotToElement.red_defense.style.opacity = mode === 'doubles' ? '1' : '0.6';
      slotToElement.blue_defense.style.opacity = mode === 'doubles' ? '1' : '0.6';
      if (mode === 'singles') {
        state.selected.red_defense = null;
        state.selected.blue_defense = null;
      }
      setActiveSlot(firstEmptySlot());
      renderLineup();
      renderPresenceStatus();
    }

    function lineupSlots() {
      return state.mode === 'doubles'
        ? ['red_defense', 'red_offense', 'blue_defense', 'blue_offense']
        : ['red_offense', 'blue_offense'];
    }

    function firstEmptySlot() {
      return lineupSlots().find((slot) => !state.selected[slot]) || null;
    }

    // The highlighted slot, if any. A filled lineup only gets one when the operator taps a slot.
    function setActiveSlot(slot) {
      if (slot && !lineupSlots().includes(slot)) {
        return;
      }
      state.activeSlot = slot;
      for (const name of slots) {
        slotToElement[name].classList.toggle('active', name === slot);
      }
    }

    function tapSlot(slot) {
      state.lineupVersion += 1;
      const held = state.activeSlot;
      if (held === slot) {
        setActiveSlot(null);
        return;
      }
      if (held && state.selected[held] && state.selected[slot]) {
        [state.selected[held], state.selected[slot]] = [state.selected[slot], state.selected[held]];
        setActiveSlot(null);
        renderLineup();
        return;
      }
      setActiveSlot(slot);
    }

    function nextEmptySlot() {
      const order = lineupSlots();
      const cur = order.indexOf(state.activeSlot);
      for (let i = cur + 1; i < order.length; i++) {
        if (!state.selected[order[i]]) return order[i];
      }
      for (let i = 0; i < cur; i++) {
        if (!state.selected[order[i]]) return order[i];
      }
      return null;
    }

    function assignPlayer(playerName) {
      if (!state.activePlayers.includes(playerName.toLowerCase())) {
        setStatus(playerName + ' is not marked present.', 'bad');
        return;
      }
      if (!state.activeSlot) {
        setStatus('Tap a slot first, then a player.', 'bad');
        return;
      }
      state.lineupVersion += 1;
      for (const slot of slots) {
        if (state.selected[slot] === playerName) {
          state.selected[slot] = null;
        }
      }
      state.selected[state.activeSlot] = playerName;
      setActiveSlot(nextEmptySlot());
      renderLineup();
    }

    function renderLineup() {
      renderSlots();
      updateSummary();
      updateReview();
      refreshOdds();
    }

    function renderSlots() {
      slotToValue.red_offense.textContent = state.selected.red_offense || 'Tap a player';
      slotToValue.red_defense.textContent = state.selected.red_defense || (state.mode === 'doubles' ? 'Tap a player' : 'Optional in singles');
      slotToValue.blue_offense.textContent = state.selected.blue_offense || 'Tap a player';
      slotToValue.blue_defense.textContent = state.selected.blue_defense || (state.mode === 'doubles' ? 'Tap a player' : 'Optional in singles');
      const balanceBtn = document.getElementById('balanceBtn');
      balanceBtn.hidden = state.mode !== 'doubles';
      balanceBtn.disabled = slots.some((slot) => !state.selected[slot]);
    }

    function renderPlayerButtons() {
      const presentPanel = document.getElementById('presentPlayersPanel');
      const awayPanel = document.getElementById('awayPlayersPanel');
      const presentHeading = document.getElementById('presentPlayersHeading');
      const awayHeading = document.getElementById('awayPlayersHeading');
      presentPanel.innerHTML = '';
      awayPanel.innerHTML = '';

      const presentNames = [];
      const awayNames = [];
      for (const name of state.players) {
        const key = name.toLowerCase();
        if (state.activePlayers.includes(key)) {
          presentNames.push(name);
        } else {
          awayNames.push(name);
        }
      }

      // Counts fetched for an earlier day must not be shown as today's.
      const counts = state.matchCounts && state.matchCounts.dayStart === localDayStart()
        ? state.matchCounts.byPlayer
        : null;

      for (const name of presentNames) {
        const row = document.createElement('div');
        row.className = 'player-item present-row';
        const assignBtn = document.createElement('button');
        assignBtn.type = 'button';
        assignBtn.className = 'btn small present-player';
        const nameLabel = document.createElement('span');
        nameLabel.className = 'player-name';
        nameLabel.textContent = name;
        assignBtn.appendChild(nameLabel);
        if (counts) {
          const countLabel = document.createElement('span');
          countLabel.className = 'today-count';
          countLabel.textContent = `${counts[name.toLowerCase()] || 0} today`;
          assignBtn.append(' ', countLabel);
        }
        assignBtn.addEventListener('click', () => assignPlayer(name));

        const demoteBtn = document.createElement('button');
        demoteBtn.type = 'button';
        demoteBtn.className = 'btn small demote';
        demoteBtn.textContent = '−';
        demoteBtn.title = `Mark ${name} away`;
        demoteBtn.addEventListener('click', () => togglePresence(name, false));

        row.appendChild(assignBtn);
        row.appendChild(demoteBtn);
        presentPanel.appendChild(row);
      }

      for (const name of awayNames) {
        const row = document.createElement('div');
        row.className = 'player-item';
        const activateBtn = document.createElement('button');
        activateBtn.type = 'button';
        activateBtn.className = 'btn small away-player';
        activateBtn.textContent = name;
        activateBtn.addEventListener('click', () => togglePresence(name, true));
        row.appendChild(activateBtn);
        awayPanel.appendChild(row);
      }

      presentHeading.textContent = `Present Players (${presentNames.length}) - tap to assign`;
      awayHeading.textContent = `Away Players (${awayNames.length}) - tap to mark present`;

      if (presentNames.length === 0) {
        presentPanel.innerHTML = "<div class='muted'>No present players yet.</div>";
      }
      if (awayNames.length === 0) {
        awayPanel.innerHTML = "<div class='muted'>No away players.</div>";
      }

      renderPresenceStatus();
    }

    function renderPresenceStatus() {
      const node = document.getElementById('presenceStatus');
      const required = state.mode === 'doubles' ? 4 : 2;
      const meta = ensureRequestMeta('presence');
      let text = `${state.activePlayers.length} present player(s). Need ${required} for ${state.mode}.`;
      if (meta.inFlightAt) {
        text += ` Refreshing present players (${formatElapsed(meta.inFlightAt)}).`;
      } else if (state.offline) {
        text += ' Presence updates are unavailable while offline.';
      } else if (meta.lastSuccessAt) {
        text += ` Updated ${formatAge(meta.lastSuccessAt)}.`;
      }
      node.textContent = text;
      node.className = 'status' + (state.activePlayers.length >= required ? ' ok' : '');
      const tooFewPresent = state.activePlayers.length < required;
      document.getElementById('suggestBtn').disabled = tooFewPresent;
      document.getElementById('randomBtn').disabled = tooFewPresent;
    }

    function renderOddsStatus() {
      const node = document.getElementById('oddsText');
      if (!node) {
        return;
      }
      const redOff = state.selected.red_offense;
      const blueOff = state.selected.blue_offense;
      const meta = ensureRequestMeta('odds');
      if (!redOff || !blueOff) {
        node.textContent = '';
        node.className = 'status';
        return;
      }
      if (meta.inFlightAt) {
        node.textContent = `Calculating odds... ${formatElapsed(meta.inFlightAt)} elapsed.`;
        node.className = 'status';
        return;
      }
      if (!state.latestOdds) {
        if (meta.lastFailureAt) {
          node.textContent = 'Could not load odds for this matchup.';
          node.className = 'status bad';
        } else {
          node.textContent = 'Pick both sides to fetch matchup odds.';
          node.className = 'status';
        }
        return;
      }

      const redPct = Math.round(state.latestOdds.probability * 100);
      const bluePct = 100 - redPct;
      const [favored, favoredPct] = redPct >= 50 ? [redOff + ' side', redPct] : [blueOff + ' side', bluePct];
      const label = oddsLabel(state.latestOdds.probability);
      const upset = hasUpsetRisk(state.latestOdds.probability);
      const badgeHtml = `<span class='badge ${label.cls}'>${label.text}</span>` +
        (upset ? `<span class='badge badge-bad'>Upset Risk</span>` : '') +
        (meta.lastSuccessAt ? `<span class='badge badge-muted'>Updated ${formatAge(meta.lastSuccessAt)}</span>` : '');
      node.innerHTML = `Odds: ${state.latestOdds.ratio} \u2014 ${favored} favored (${favoredPct}%) \u2014 Predicted: ${state.latestOdds.predicted} ${badgeHtml}`;
      node.className = 'status ok';
    }

    function setScore(side, score) {
      if (side === 'red') {
        state.score1 = score;
      } else {
        state.score2 = score;
      }
      renderScoreButtons();
      updateSummary();
      updateReview();
      updateScoreHint();
    }

    function renderScoreButtons() {
      const redPanel = document.getElementById('scoreRed');
      const bluePanel = document.getElementById('scoreBlue');
      redPanel.innerHTML = '';
      bluePanel.innerHTML = '';
      for (let i = 0; i <= 5; i += 1) {
        const redBtn = document.createElement('button');
        redBtn.type = 'button';
        redBtn.className = 'btn score red-team' + (state.score1 === i ? ' active' : '');
        redBtn.textContent = String(i);
        redBtn.addEventListener('click', () => setScore('red', i));
        redPanel.appendChild(redBtn);

        const blueBtn = document.createElement('button');
        blueBtn.type = 'button';
        blueBtn.className = 'btn score blue-team' + (state.score2 === i ? ' active' : '');
        blueBtn.textContent = String(i);
        blueBtn.addEventListener('click', () => setScore('blue', i));
        bluePanel.appendChild(blueBtn);
      }
    }

    function buildPayload() {
      const redOff = state.selected.red_offense;
      const blueOff = state.selected.blue_offense;
      if (!redOff || !blueOff) {
        throw new Error('Select both offense players first.');
      }

      let team1 = [redOff.toLowerCase()];
      let team2 = [blueOff.toLowerCase()];

      if (state.mode === 'doubles') {
        const redDef = state.selected.red_defense;
        const blueDef = state.selected.blue_defense;
        if (!redDef || !blueDef) {
          throw new Error('Select both defense players for doubles.');
        }
        team1 = [redOff.toLowerCase(), redDef.toLowerCase()];
        team2 = [blueOff.toLowerCase(), blueDef.toLowerCase()];
      }

      if (state.score1 === null || state.score2 === null) {
        throw new Error('Select both scores before submit.');
      }

      return { team1, team2, score1: state.score1, score2: state.score2 };
    }

    function emptyLineup() {
      state.lineupVersion += 1;
      state.selected = {
        red_offense: null,
        red_defense: null,
        blue_offense: null,
        blue_defense: null,
      };
      setActiveSlot(firstEmptySlot());
      renderLineup();
    }

    function clearSelection() {
      emptyLineup();
      setStatus('Cleared lineup.');
    }

    function resetScore() {
      state.score1 = null;
      state.score2 = null;
      renderScoreButtons();
      updateSummary();
      updateReview();
      updateScoreHint();
    }

    // The only automatic suggestion. Failing leaves the slots empty without disturbing the submit.
    function suggestNextLineup() {
      emptyLineup();
      requestLineup('suggest', suggestionRequest(), { skipAutoOffline: true }).catch(() => {});
    }

    function displayNameForKey(playerName) {
      const found = state.players.find((candidate) => candidate.toLowerCase() === playerName.toLowerCase());
      return found || playerName;
    }

    // A play session is one calendar day in the phone's local time.
    function localDayStart() {
      const midnight = new Date();
      midnight.setHours(0, 0, 0, 0);
      return midnight.toISOString();
    }

    async function refreshPresence() {
      if (state.offline) {
        return;
      }
      const requestVersion = ++state.presenceRequestVersion;
      const dayStart = localDayStart();
      let payload;
      try {
        const response = await apiFetch(`/api/presence?day_start=${encodeURIComponent(dayStart)}`, {
          trackKey: 'presence',
          trackLabel: 'present players',
        });
        if (!response.ok) {
          throw new Error('Could not load present players.');
        }
        payload = await response.json();
      } catch (error) {
        if (requestVersion !== state.presenceRequestVersion) {
          return;
        }
        state.matchCounts = null;
        renderPlayerButtons();
        throw error;
      }
      if (requestVersion !== state.presenceRequestVersion) {
        return;
      }
      state.activePlayers = (payload.items || []).map((name) => name.toLowerCase());
      state.matchCounts = {
        dayStart,
        byPlayer: Object.fromEntries(
          Object.entries(payload.match_counts || {}).map(([name, count]) => [name.toLowerCase(), count]),
        ),
      };
      renderPlayerButtons();
    }

    function refreshPresenceInBackground() {
      refreshPresence().catch((e) => {
        if (!state.offline) {
          setStatus(e.message, 'bad');
        }
      });
    }

    async function togglePresence(playerName, forceActive = null) {
      const key = playerName.toLowerCase();
      const nextActive = forceActive === null ? !state.activePlayers.includes(key) : !!forceActive;
      const response = await apiFetch('/api/presence', {
        method: 'POST',
        trackKey: 'presence',
        trackLabel: 'present players',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: key, active: nextActive }),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        setStatus(payload.error || 'Could not update present players.', 'bad');
        return;
      }
      await refreshPresence();
      setStatus(`${payload.name} marked ${payload.active ? 'present' : 'away'}.`, 'ok');
    }

    function selectedKeysPayload() {
      return {
        red_offense: state.selected.red_offense ? state.selected.red_offense.toLowerCase() : null,
        red_defense: state.selected.red_defense ? state.selected.red_defense.toLowerCase() : null,
        blue_offense: state.selected.blue_offense ? state.selected.blue_offense.toLowerCase() : null,
        blue_defense: state.selected.blue_defense ? state.selected.blue_defense.toLowerCase() : null,
      };
    }

    function applySelectedFromApi(selected) {
      state.selected = {
        red_offense: selected.red_offense ? displayNameForKey(selected.red_offense) : null,
        red_defense: selected.red_defense ? displayNameForKey(selected.red_defense) : null,
        blue_offense: selected.blue_offense ? displayNameForKey(selected.blue_offense) : null,
        blue_defense: selected.blue_defense ? displayNameForKey(selected.blue_defense) : null,
      };
      setActiveSlot(firstEmptySlot());
      renderLineup();
    }

    // Applies a server-built lineup, unless the operator has touched the lineup since asking for it.
    async function requestLineup(kind, body, options = {}) {
      const version = ++state.lineupVersion;
      let response;
      let payload;
      try {
        response = await apiFetch(`/api/lineup/${kind}`, {
          ...options,
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        payload = await response.json().catch(() => ({}));
      } catch (error) {
        if (version !== state.lineupVersion) {
          return null;
        }
        throw error;
      }
      if (version !== state.lineupVersion) {
        return null;
      }
      if (response.ok) {
        applySelectedFromApi(payload.selected || {});
      }
      return { ok: response.ok, error: payload.error };
    }

    async function lineupFromButton(kind, body, success, failure) {
      if (state.offline) {
        setStatus('API offline. Leaderboard cache only.', 'bad');
        return;
      }
      const result = await requestLineup(kind, body);
      if (!result) {
        return;
      }
      if (result.ok) {
        setStatus(success, 'ok');
      } else {
        setStatus(result.error || failure, 'bad');
      }
    }

    function suggestionRequest() {
      return { mode: state.mode, day_start: localDayStart() };
    }

    async function suggestLineup() {
      await lineupFromButton('suggest', suggestionRequest(), 'Suggested lineup assigned.', 'Could not suggest a lineup.');
      // Another phone may have submitted a match since the counts were shown.
      refreshPresenceInBackground();
    }

    function randomizeLineup() {
      return lineupFromButton('random', { mode: state.mode }, 'Random lineup assigned from present players.', 'Could not build random lineup.');
    }

    function balanceTeams() {
      return lineupFromButton('auto', { mode: state.mode, selected: selectedKeysPayload() }, 'Teams balanced for best match quality.', 'Could not balance teams.');
    }

    function leaderboardPlayerKey(row) {
      return typeof row.player_id === 'string' ? row.player_id : row.name.toLowerCase();
    }

    function leaderboardFormKey(data) {
      const raw = data && typeof data.recent_form_5 === 'string'
        ? data.recent_form_5.toUpperCase().replace(/[^WL]/g, '').slice(-5)
        : '';
      let score = null;
      if (data && typeof data.form_score === 'number' && Number.isFinite(data.form_score)) {
        score = data.form_score;
      } else if (data && data.form_score !== null && raw.length > 0) {
        const wins = [...raw].filter(ch => ch === 'W').length;
        score = Math.round(((wins + 0.5 * (5 - raw.length)) / 5) * 1000) / 1000;
      }
      return {
        active: score !== null,
        score: score ?? -1,
        padded: raw.padStart(5, '\u00b7'),
        played: raw.length,
      };
    }

    function compareLeaderboardForm(a, b) {
      const s = state.playerStats || {};
      const fa = leaderboardFormKey(s[leaderboardPlayerKey(a)]);
      const fb = leaderboardFormKey(s[leaderboardPlayerKey(b)]);
      if (fa.active !== fb.active) return fb.active ? 1 : -1;
      if (fa.active) {
        if (fb.score !== fa.score) return fb.score - fa.score;
        const rank = ch => (ch === 'W' ? 2 : ch === 'L' ? 0 : 1);
        for (let i = 4; i >= 0; i--) {
          const diff = rank(fb.padded[i]) - rank(fa.padded[i]);
          if (diff !== 0) return diff;
        }
        if (fb.played !== fa.played) return fb.played - fa.played;
      }
      return Number(a.position || 999) - Number(b.position || 999);
    }

    function leaderboardSortValue(row) {
      const s = state.playerStats;
      const k = leaderboardPlayerKey(row);
      if (state.leaderboardSort === 'offense') return Number(row.offense_level || 0);
      if (state.leaderboardSort === 'defense') return Number(row.defense_level || 0);
      if (state.leaderboardSort === 'streak') return s && s[k] ? Number(s[k].streak || 0) : 0;
      if (state.leaderboardSort === 'improved') return s && s[k] ? Number(s[k].improved || 0) : 0;
      return Number(row.level || 0);
    }

    function formatLeaderboardRating(value, activeSystem = state.leaderboardSystem) {
      if (activeSystem === 'elo') {
        return String(Math.round(Number(value || 0)));
      }
      return String(value);
    }

    function leaderboardMetric(row) {
      const s = state.playerStats;
      const k = leaderboardPlayerKey(row);
      if (state.leaderboardSort === 'offense') return formatLeaderboardRating(row.offense_level);
      if (state.leaderboardSort === 'defense') return formatLeaderboardRating(row.defense_level);
      if (state.leaderboardSort === 'form') {
        const f = s && s[k] && typeof s[k].recent_form_5 === 'string' ? s[k].recent_form_5 : '';
        if (!f) return '\u2014';
        return f.split('').map(c => `<span class='form-${c.toLowerCase()}'>${c}</span>`).join(' ');
      }
      if (state.leaderboardSort === 'streak') return s && s[k] ? String(s[k].streak) : '\u2014';
      if (state.leaderboardSort === 'improved') {
        if (!s || !s[k]) return '\u2014';
        const raw = s[k].improved;
        const v = state.leaderboardSystem === 'elo' ? Math.round(Number(raw || 0)) : raw;
        return `<span class='${Number(v) >= 0 ? "delta-pos" : "delta-neg"}'>${Number(v) >= 0 ? '+' : ''}${v}</span>`;
      }
      return formatLeaderboardRating(row.level);
    }

    function applyLeaderboardFilter(items) {
      return items;
    }

    function setLeaderboardSystem(system) {
      state.leaderboardSystem = system;
      if (system === 'elo' && state.leaderboardSort !== 'improved' && state.leaderboardFilter !== 'all') {
        setLeaderboardFilter('all');
      } else {
        updateLeaderboardControls();
      }
      state.playerStats = null;
      state.playerStatsScope = null;
      state.playerStatsSystem = null;
      state.expandedPlayer = null;
      [['systemTrueSkillBtn', 'trueskill'], ['systemEloBtn', 'elo']].forEach(([id, value]) => {
        const button = document.getElementById(id);
        if (!button) return;
        const selected = system === value;
        button.classList.toggle('active', selected);
        button.setAttribute('aria-pressed', String(selected));
      });

      if (state.offline) {
        const cached = readCachedLeaderboard(system);
        state.leaderboardCacheAt = cached.cachedAt ? Date.parse(cached.cachedAt) : null;
        restoreLeaderboardSnapshot(cached);
        renderOfflineBanner();
        renderLeaderboardFreshness();
        renderLiveStatus();
        return;
      }

      state.leaderboardItems = [];
      state.leaderboardItemsSystem = null;
      const body = document.getElementById('leaderboardBody');
      if (body) {
        body.innerHTML = "<tr><td colspan='3'>Loading standings...</td></tr>";
      }

      refreshLeaderboard().catch(() => undefined);
      const needsStats = ['form', 'streak', 'improved'].includes(state.leaderboardSort);
      if (needsStats) {
        fetchLeaderboardStats().catch(() => undefined);
      }
    }

    function setLeaderboardSort(mode) {
      if (mode === 'improved' && state.leaderboardFilter === 'all' && state.leaderboardSystem !== 'elo') {
        return;
      }
      state.leaderboardSort = mode;
      if (state.leaderboardSystem === 'elo') {
        if (mode === 'improved' && state.leaderboardFilter === 'all') setLeaderboardFilter('this_week');
        else if (mode !== 'improved' && state.leaderboardFilter !== 'all') setLeaderboardFilter('all');
      }
      updateLeaderboardControls();
      const ids = ['sortTotalBtn','sortAtkBtn','sortDefBtn','sortFormBtn','sortStreakBtn','sortImprovedBtn'];
      const modes = ['total','offense','defense','form','streak','improved'];
      const headers = ['Total','Offense','Defense','Form','Streak','Improved'];
      ids.forEach((id, i) => {
        const selected = modes[i] === mode;
        const button = document.getElementById(id);
        button.classList.toggle('active', selected);
        button.setAttribute('aria-pressed', String(selected));
      });
      const hdr = document.getElementById('lbMetricHeader');
      if (hdr) hdr.textContent = headers[modes.indexOf(mode)] || 'Total';
      const hint = document.getElementById('metricHint');
      if (hint) {
        hint.textContent = mode === 'improved'
          ? (state.leaderboardSystem === 'elo'
            ? 'Improved: net change in full-history Elo during the selected period.'
            : 'Improved: delta on all-time leaderboard baseline.')
          : '';
      }
      const statsNeeded = ['form','streak','improved'].includes(mode);
      if (
        statsNeeded && !state.offline &&
        (
          !state.playerStats ||
          state.playerStatsScope !== state.leaderboardFilter ||
          state.playerStatsSystem !== state.leaderboardSystem
        )
      ) {
        fetchLeaderboardStats().catch(() => undefined);
      } else {
        renderLeaderboard(state.leaderboardItems);
        if (!state.offline && state.leaderboardSource === 'live') cacheLeaderboard(state.leaderboardItems);
      }
    }

    function fetchLeaderboardStats() {
      const requestVersion = state.statsRequestVersion + 1;
      const requestScope = state.leaderboardFilter;
      const requestSystem = state.leaderboardSystem;
      state.statsRequestVersion = requestVersion;
      return apiFetch(
        '/api/stats?scope=' + encodeURIComponent(requestScope) + '&system=' + encodeURIComponent(requestSystem),
        {
          trackKey: 'stats',
          trackLabel: 'leaderboard stats',
        },
      )
        .then(r => {
          if (!r.ok) {
            throw new Error('Could not load leaderboard stats.');
          }
          return r.json();
        })
        .then(data => {
          if (
            requestVersion !== state.statsRequestVersion ||
            requestScope !== state.leaderboardFilter ||
            requestSystem !== state.leaderboardSystem
          ) {
            return data;
          }
          state.playerStats = data;
          state.playerStatsScope = requestScope;
          state.playerStatsSystem = requestSystem;
          if (state.leaderboardItemsSystem === requestSystem) {
            renderLeaderboard(state.leaderboardItems);
            if (state.leaderboardSource === 'live') cacheLeaderboard(state.leaderboardItems, requestSystem);
          }
          return data;
        });
    }

    function setLeaderboardFilter(f) {
      state.leaderboardFilter = f;
      state.playerStats = null;
      state.playerStatsScope = null;
      state.playerStatsSystem = null;
      document.getElementById('filterAllBtn').classList.toggle('active', f === 'all');
      document.getElementById('filterThisQuarterBtn').classList.toggle('active', f === 'this_quarter');
      document.getElementById('filterThisMonthBtn').classList.toggle('active', f === 'this_month');
      document.getElementById('filterThisWeekBtn').classList.toggle('active', f === 'this_week');
      [['filterAllBtn', 'all'], ['filterThisQuarterBtn', 'this_quarter'],
       ['filterThisMonthBtn', 'this_month'], ['filterThisWeekBtn', 'this_week']].forEach(([id, scope]) => {
        const button = document.getElementById(id);
        button.setAttribute('aria-pressed', String(f === scope));
      });

      if (f === 'all' && state.leaderboardSort === 'improved') {
        setLeaderboardSort('total');
      }
      updateLeaderboardControls();

      if (!state.offline) {
        refreshLeaderboard().catch(() => undefined);
      }

      const needsStats = ['form', 'streak', 'improved'].includes(state.leaderboardSort);
      if (needsStats && !state.offline) {
        fetchLeaderboardStats().catch(() => undefined);
      }
    }

    function updateLeaderboardControls() {
      document.getElementById('sortImprovedBtn').disabled =
        state.leaderboardSystem !== 'elo' && state.leaderboardFilter === 'all';
      for (const id of ['filterThisQuarterBtn', 'filterThisMonthBtn', 'filterThisWeekBtn']) {
        document.getElementById(id).disabled =
          state.leaderboardSystem === 'elo' && state.leaderboardSort !== 'improved';
      }
    }

    function renderLeaderboard(items) {
      state.leaderboardItems = items || [];
      const body = document.getElementById('leaderboardBody');
      const filtered = applyLeaderboardFilter(state.leaderboardItems).filter(row =>
        state.leaderboardSystem !== 'elo' || state.leaderboardSort !== 'improved' ||
        Boolean(state.playerStats && state.playerStats[leaderboardPlayerKey(row)])
      );
      if (!filtered || filtered.length === 0) {
        body.innerHTML = state.leaderboardSystem === 'elo' && !state.offline
          ? "<tr><th colspan='3'>Ranked</th></tr><tr><td colspan='3'>No qualified players.</td></tr><tr><th colspan='3'>Provisional</th></tr>"
          : "<tr><td colspan='3'>No players found.</td></tr>";
        return;
      }
      const ordered = [...filtered].sort((a, b) => {
        if (state.leaderboardSystem === 'elo' && a.qualified !== b.qualified) return a.qualified ? -1 : 1;
        if (state.leaderboardSort === 'form') {
          return compareLeaderboardForm(a, b);
        }
        const diff = leaderboardSortValue(b) - leaderboardSortValue(a);
        if (diff !== 0) return diff;
        return Number(a.position || 999) - Number(b.position || 999);
      });
      body.replaceChildren();
      if (state.leaderboardSystem === 'elo') {
        const heading = document.createElement('tr');
        heading.innerHTML = "<th colspan='3'>Ranked</th>";
        body.appendChild(heading);
        if (!ordered.some(row => row.qualified)) {
          const empty = document.createElement('tr');
          empty.innerHTML = "<td colspan='3'>No qualified players.</td>";
          body.appendChild(empty);
        }
      }
      let qualifiedIndex = 0;
      let provisionalHeading = false;
      ordered.forEach((row, idx) => {
        const provisional = state.leaderboardSystem === 'elo' && !row.qualified;
        if (provisional && !provisionalHeading) {
          const heading = document.createElement('tr');
          heading.innerHTML = "<th colspan='3'>Provisional</th>";
          body.appendChild(heading);
          provisionalHeading = true;
        }
        const playerKey = leaderboardPlayerKey(row);
        const tr = document.createElement('tr');
        tr.className = 'lrow';
        const rank = document.createElement('td');
        rank.textContent = provisional ? '' : String(state.leaderboardSystem === 'elo' ? ++qualifiedIndex : idx + 1);
        const player = document.createElement('td');
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'profile-toggle';
        button.textContent = row.name;
        button.setAttribute('aria-expanded', 'false');
        button.addEventListener('click', () => togglePlayerHistory(tr, playerKey));
        const sub = document.createElement('div');
        sub.className = 'sub';
        sub.textContent = `Off\u00a0${formatLeaderboardRating(row.offense_level)} \u00b7 Def\u00a0${formatLeaderboardRating(row.defense_level)}` +
          (provisional ? ` \u00b7 Elo ${row.level} \u00b7 ${row.match_count}/20 matches` : '');
        player.append(button, sub);
        const metric = document.createElement('td');
        metric.innerHTML = leaderboardMetric(row);
        tr.append(rank, player, metric);
        body.appendChild(tr);
      });
    }

    function formatSignedDelta(value, activeSystem = state.leaderboardSystem) {
      const numeric = Number(value || 0);
      const formatted = activeSystem === 'elo' ? String(Math.round(numeric)) : numeric.toFixed(1);
      return `<span class='${numeric >= 0 ? 'delta-pos' : 'delta-neg'}'>${numeric >= 0 ? '+' : ''}${formatted}</span>`;
    }

    function recentFormText(form) {
      if (!form) return 'No recent form';
      return form.split('').map(ch => ch === 'W' ? `<span class='form-w'>W</span>` : `<span class='form-l'>L</span>`).join(' ');
    }

    function renderProfileOpponentCard(label, item, actionLabel, playerKey) {
      if (!item) {
        return `<div class='profile-card'><div class='label'>${label}</div><div class='value'>No data yet</div></div>`;
      }
      return `<div class='profile-card'>` +
        `<div class='label'>${label}</div>` +
        `<div class='value'>${item.player}</div>` +
        `<div class='subvalue'>${item.wins}-${item.losses}` + (item.draws ? ` (${item.draws}D)` : '') + ` in ${item.matches} match${item.matches === 1 ? '' : 'es'}</div>` +
        (actionLabel
          ? `<div class='subvalue' style='margin-top:8px;'><button class='btn small' type='button' onclick='openPlayerH2H("${playerKey}", "${item.player.toLowerCase()}")'>${actionLabel}</button></div>`
          : '') +
        `</div>`;
    }

    function renderRecentMatches(matches, activeSystem = state.leaderboardSystem) {
      if (!matches || matches.length === 0) {
        return `<div class='kv'>No matches recorded yet.</div>`;
      }
      return matches.map(match => {
        const result = match.won ? `<span class='form-w'>W</span>` : `<span class='form-l'>L</span>`;
        const date = match.timestamp ? match.timestamp.slice(0, 10) : '?';
        const lineup = `${match.team.join(' + ')} vs ${match.opponents.join(' + ')}`;
        return `<div class='recent-match'>` +
          `<div class='kv'>${result} ${date} <strong>${match.score_for}-${match.score_against}</strong></div>` +
          `<div class='sub'>${lineup}</div>` +
          `<div class='kv'>Off ${formatSignedDelta(match.delta.offense, activeSystem)} Def ${formatSignedDelta(match.delta.defense, activeSystem)}</div>` +
          `</div>`;
      }).join('');
    }

    function renderPlayerProfile(data, activeSystem = state.leaderboardSystem) {
      const summary = data.summary || {};
      const bestPartner = renderProfileOpponentCard('Best Partner', data.best_partner, '', data.player);
      const toughestOpponent = renderProfileOpponentCard('Toughest Opponent', data.toughest_opponent, 'Open H2H', data.player);
      const streakValue = summary.streak ? `${summary.streak} straight wins` : 'No current streak';
      return `<div class='profile-panel'>` +
        `<div class='profile-header'>` +
          `<div>` +
            `<div class='profile-title'>${displayNameForKey(data.player)}</div>` +
            `<div class='profile-meta'>${summary.wins || 0}-${(summary.games || 0) - (summary.wins || 0)} in ${summary.games || 0} match${summary.games === 1 ? '' : 'es'} · ${Math.round((summary.win_rate || 0) * 100)}% win rate</div>` +
          `</div>` +
          `<div class='profile-meta'>Form ${recentFormText(summary.recent_form_5 || '')}</div>` +
        `</div>` +
        (activeSystem === 'elo'
          ? `<div class='profile-meta'>${data.qualified ? 'Qualified' : `Provisional · ${data.match_count}/20 matches`} · Changes show full-history Elo observed in the selected period.</div>`
          : '') +
        `<div class='profile-cards'>` +
          `<div class='profile-card'><div class='label'>Current Streak</div><div class='value'>${streakValue}</div><div class='subvalue'>Last match ${summary.last_match ? summary.last_match.slice(0, 10) : 'n/a'}</div></div>` +
          bestPartner +
          toughestOpponent +
        `</div>` +
        `<div class='trend-row'>` +
          `<div class='trend-pill'><div class='label'>Offense Trend</div><div class='value'>${formatSignedDelta((data.trend || {}).offense, activeSystem)}</div><div class='subvalue'>Recent matches</div></div>` +
          `<div class='trend-pill'><div class='label'>Defense Trend</div><div class='value'>${formatSignedDelta((data.trend || {}).defense, activeSystem)}</div><div class='subvalue'>Recent matches</div></div>` +
        `</div>` +
        `<div>` +
          `<div style='font-size:0.75rem;color:var(--muted);margin-bottom:6px;text-transform:uppercase;letter-spacing:0.04em;'>Recent Matches</div>` +
          renderRecentMatches(data.recent_matches || [], activeSystem) +
        `</div>` +
        `<div class='profile-actions'>` +
          `<button class='btn small' type='button' onclick='setLeaderboardFilter(state.leaderboardFilter)'>Refresh Scope</button>` +
        `</div>` +
      `</div>`;
    }

    /* exported openPlayerH2H */
    function openPlayerH2H(playerKey, otherPlayerKey) {
      setStep(2);
      setMode('singles');
      state.selected.red_offense = displayNameForKey(playerKey);
      state.selected.blue_offense = displayNameForKey(otherPlayerKey);
      state.selected.red_defense = null;
      state.selected.blue_defense = null;
      state.lineupVersion += 1;
      setActiveSlot(firstEmptySlot());
      state.h2hOpen = true;
      renderSlots();
      updateSummary();
      updateReview();
      refreshH2H();
    }

    async function togglePlayerHistory(rowEl, playerKey) {
      if (state.offline) {
        return;
      }
      const nextEl = rowEl.nextElementSibling;
      if (nextEl && nextEl.classList.contains('expand-row')) {
        nextEl.remove();
        rowEl.querySelector('.profile-toggle').setAttribute('aria-expanded', 'false');
        if (state.expandedPlayer === playerKey) state.expandedPlayer = null;
        return;
      }
      state.expandedPlayer = playerKey;
      const requestSystem = state.leaderboardSystem;
      rowEl.querySelector('.profile-toggle').setAttribute('aria-expanded', 'true');
      const tr = document.createElement('tr');
      tr.className = 'expand-row';
      const td = document.createElement('td');
      td.colSpan = 3;
      td.className = 'expand-panel';
      td.innerHTML = '<div class="kv">Loading player profile...</div>';
      tr.appendChild(td);
      rowEl.after(tr);
      try {
        const resp = await apiFetch(
          `/api/player/${encodeURIComponent(playerKey)}/profile?scope=${encodeURIComponent(state.leaderboardFilter)}&system=${encodeURIComponent(requestSystem)}&recent_limit=5`,
          {
            trackKey: 'profile',
            trackLabel: 'player profile',
          },
        );
        if (!resp.ok) { td.innerHTML = '<div class="kv">No profile available.</div>'; return; }
        const data = await resp.json();
        td.innerHTML = renderPlayerProfile(data, requestSystem);
      } catch { td.innerHTML = '<div class="kv">Could not load profile.</div>'; }
    }

    function updateSummary() {
      const red = formatTeamDisplay('red');
      const blue = formatTeamDisplay('blue');
      const score = (state.score1 === null || state.score2 === null) ? '?-?' : `${state.score1}-${state.score2}`;
      document.getElementById('summaryText').textContent = `${state.mode.toUpperCase()} | Red: ${red} vs Blue: ${blue} | Score: ${score}`;
      document.getElementById('redScoreLabel').textContent = red;
      document.getElementById('blueScoreLabel').textContent = blue;
      document.getElementById('nextBtn').disabled = !isStepComplete(state.step);
      for (let i = 1; i <= 4; i++) {
        stepButtons[i].disabled = !isStepReachable(i);
      }
    }

    function isStepComplete(step) {
      if (step === 1) return true;
      if (step === 2) {
        if (!state.selected.red_offense || !state.selected.blue_offense) return false;
        if (state.mode === 'doubles' && (!state.selected.red_defense || !state.selected.blue_defense)) return false;
        return true;
      }
      if (step === 3) {
        if (state.score1 === null || state.score2 === null) return false;
        return Math.max(state.score1, state.score2) === 5 && Math.min(state.score1, state.score2) !== 5;
      }
      return true;
    }

    function isStepReachable(step) {
      for (let i = 1; i < step; i++) {
        if (!isStepComplete(i)) return false;
      }
      return true;
    }

    function isFinishedScore(score1, score2) {
      if (score1 === null || score2 === null) {
        return false;
      }
      return Math.max(score1, score2) === 5 && Math.min(score1, score2) !== 5;
    }

    function parsePredictedLosingGoals(predicted) {
      if (!predicted || typeof predicted !== 'string') {
        return null;
      }
      const parts = predicted.split('-').map((value) => Number.parseInt(value, 10));
      if (parts.length !== 2 || Number.isNaN(parts[0]) || Number.isNaN(parts[1])) {
        return null;
      }
      return Math.min(parts[0], parts[1]);
    }

    function classifyQuipCategory(probability, predicted, score1, score2) {
      if (!isFinishedScore(score1, score2)) {
        return null;
      }

      const winnerGoals = Math.max(score1, score2);
      const loserGoals = Math.min(score1, score2);
      const margin = winnerGoals - loserGoals;
      const redFavored = probability >= 0.5;
      const redWon = score1 > score2;
      const upset = redWon !== redFavored;
      const confidence = Math.max(probability, 1 - probability);
      const predictedLosingGoals = parsePredictedLosingGoals(predicted);

      if (winnerGoals === 5 && loserGoals <= 1) {
        return 'total_stomp';
      }
      if (margin === 1) {
        return 'nail_biter';
      }
      if (upset) {
        return 'upset_win';
      }
      if (Math.abs(probability - 0.5) <= 0.06) {
        return 'even_match_outcome';
      }
      if (confidence >= 0.7 && (margin >= 3 || (predictedLosingGoals !== null && loserGoals <= predictedLosingGoals))) {
        return 'expected_blowout';
      }
      return 'expected_close_win';
    }

    function selectQuipForCategory(category) {
      const options = QUIPS_BY_CATEGORY[category] || [];
      if (!options.length) {
        return 'Table speaks louder than predictions.';
      }

      let index = Math.floor(Math.random() * options.length);
      const previous = state.lastQuipIndexByCategory[category];
      if (options.length > 1 && previous === index) {
        index = (index + 1 + Math.floor(Math.random() * (options.length - 1))) % options.length;
      }

      state.lastQuipIndexByCategory[category] = index;
      return options[index];
    }

    function resolveCurrentQuip() {
      if (!state.latestOdds) {
        state.currentQuipKey = null;
        state.currentQuipText = null;
        state.currentQuipCategory = null;
        return null;
      }

      const category = classifyQuipCategory(
        state.latestOdds.probability,
        state.latestOdds.predicted,
        state.score1,
        state.score2,
      );
      if (!category) {
        state.currentQuipKey = null;
        state.currentQuipText = null;
        state.currentQuipCategory = null;
        return null;
      }

      const key = `${category}|${state.latestOdds.predicted}|${state.score1}-${state.score2}`;
      if (state.currentQuipKey === key && state.currentQuipText) {
        return { category: state.currentQuipCategory, text: state.currentQuipText };
      }

      state.currentQuipCategory = category;
      state.currentQuipKey = key;
      state.currentQuipText = selectQuipForCategory(category);
      return { category: category, text: state.currentQuipText };
    }

    function updateScoreHint() {
      const node = document.getElementById('scoreHint');
      if (!node) return;
      if (!state.latestOdds) {
        node.textContent = 'Pick players to see odds and matchup context.';
        return;
      }

      let topLine = `Predicted: ${state.latestOdds.predicted}`;
      if (state.score1 !== null && state.score2 !== null) {
        topLine += `  |  Final: ${state.score1}-${state.score2}`;
      }
      node.innerHTML = '';
      const topNode = document.createElement('div');
      topNode.textContent = topLine;
      node.appendChild(topNode);
      const quip = resolveCurrentQuip();
      if (quip) {
        const quipNode = document.createElement('div');
        quipNode.style.marginTop = '10px';
        const em = document.createElement('em');
        em.textContent = quip.text;
        quipNode.appendChild(em);
        node.appendChild(quipNode);
      }
    }

    function updateReview() {
      const review = document.getElementById('reviewText');
      try {
        const payload = buildPayload();
        const redDisplay = formatTeamDisplay('red', ' + ');
        const blueDisplay = formatTeamDisplay('blue', ' + ');
        const winner = payload.score1 > payload.score2 ? redDisplay : blueDisplay;
        const oddsText = state.latestOdds
          ? `<div><strong>Odds:</strong> ${state.latestOdds.ratio} (${Math.round(state.latestOdds.probability * 100)}% red-side win)</div>`
          : '';
        const quipState = resolveCurrentQuip();
        const quip = quipState
          ? `<div class='review-quip'>${quipState.text}</div>`
          : '';
        review.innerHTML =
          `<div><strong>Red:</strong> ${redDisplay}</div>` +
          `<div><strong>Blue:</strong> ${blueDisplay}</div>` +
          `<div class='review-score'>Final Score: ${payload.score1} - ${payload.score2}</div>` +
          `<div><strong>Winner:</strong> ${winner}</div>` +
          oddsText +
          quip;
      } catch {
        review.textContent = 'Complete lineup and score to enable submit.';
      }
    }

    function teamDisplayMembers(team, placeholder = '?') {
      if (team === 'red') {
        return state.mode === 'doubles'
          ? [state.selected.red_defense || placeholder, state.selected.red_offense || placeholder]
          : [state.selected.red_offense || placeholder];
      }
      return state.mode === 'doubles'
        ? [state.selected.blue_defense || placeholder, state.selected.blue_offense || placeholder]
        : [state.selected.blue_offense || placeholder];
    }

    function formatTeamDisplay(team, separator = ' / ', placeholder = '?') {
      return teamDisplayMembers(team, placeholder).join(separator);
    }

    function setStep(step) {
      if (state.offline) {
        setStatus('API offline. Leaderboard cache only.', 'bad');
        return;
      }
      const target = Math.max(1, Math.min(step, 4));
      for (let i = 1; i < target; i++) {
        if (!isStepComplete(i)) return;
      }
      state.step = target;
      closeTournamentView();
      adminMatchesSection.classList.remove('active');
      adminNavBtn.classList.remove('active');
      matchEntryNavBtn.classList.add('active');
      for (let i = 1; i <= 4; i += 1) {
        stepButtons[i].classList.toggle('active', i === state.step);
        stepSections[i].classList.toggle('active', i === state.step);
        stepButtons[i].disabled = !isStepReachable(i);
      }
      leaderboardSection.classList.toggle('active', state.step === 1);
      document.getElementById('backBtn').style.visibility = state.step === 1 ? 'hidden' : 'visible';
      document.getElementById('nextBtn').style.display = state.step === 4 ? 'none' : 'inline-block';
      document.getElementById('submitBtn').style.display = state.step === 4 ? 'inline-block' : 'none';
      document.getElementById('nextBtn').disabled = !isStepComplete(state.step);
      if (state.step === 4) {
        updateReview();
      }
      if (state.step === 2) {
        refreshPresenceInBackground();
      }
    }

    function setAdminTab(tab) {
      state.adminTab = tab === 'players' ? 'players' : 'matches';
      const matchesBtn = document.getElementById('adminTabMatchesBtn');
      const playersBtn = document.getElementById('adminTabPlayersBtn');
      const matchesPanel = document.getElementById('adminMatchesPanel');
      const playersPanel = document.getElementById('adminPlayersPanel');
      const isPlayers = state.adminTab === 'players';
      matchesBtn.classList.toggle('active', !isPlayers);
      playersBtn.classList.toggle('active', isPlayers);
      matchesBtn.setAttribute('aria-selected', String(!isPlayers));
      playersBtn.setAttribute('aria-selected', String(isPlayers));
      matchesPanel.style.display = isPlayers ? 'none' : 'block';
      playersPanel.style.display = isPlayers ? 'block' : 'none';
      if (isPlayers) {
        loadAdminPlayers().catch((e) => setAdminPlayersStatus(e.message, 'bad'));
      } else {
        loadAdminMatches().catch((e) => setAdminMatchesStatus(e.message, 'bad'));
      }
    }

    function showAdminView() {
      if (state.offline || !state.isAdmin) {
        return;
      }
      closeTournamentView();
      for (let i = 1; i <= 4; i += 1) {
        stepButtons[i].classList.remove('active');
        stepSections[i].classList.remove('active');
      }
      leaderboardSection.classList.remove('active');
      adminMatchesSection.classList.add('active');
      matchEntryNavBtn.classList.remove('active');
      adminNavBtn.classList.add('active');
      document.getElementById('backBtn').style.visibility = 'visible';
      document.getElementById('nextBtn').style.display = 'none';
      document.getElementById('submitBtn').style.display = 'none';
      setAdminTab(state.adminTab);
    }

    const tournamentPanel = window.attachTournamentPanel(apiFetch, createIdempotencyKey, () => {
      invalidatePlayerStatsCache();
      return refreshLeaderboard().catch(e => setStatus(e.message, 'bad'));
    });

    function closeTournamentView() {
      if (tournamentsSection.classList.contains('active')) tournamentPanel.invalidate();
      tournamentsSection.classList.remove('active');
      tournamentNavBtn.classList.remove('active');
      document.body.classList.remove('tournament-mode');
    }

    function showTournamentView() {
      if (state.offline || tournamentNavBtn.hidden) return;
      for (let i = 1; i <= 4; i += 1) {
        stepButtons[i].classList.remove('active');
        stepSections[i].classList.remove('active');
      }
      leaderboardSection.classList.remove('active');
      adminMatchesSection.classList.remove('active');
      matchEntryNavBtn.classList.remove('active');
      adminNavBtn.classList.remove('active');
      tournamentsSection.classList.add('active');
      tournamentNavBtn.classList.add('active');
      document.body.classList.add('tournament-mode');
      tournamentPanel.open();
    }

    async function refreshLeaderboard() {
      const requestSystem = state.leaderboardSystem;
      if (state.offline) {
        const cached = readCachedLeaderboard(requestSystem);
        state.leaderboardCacheAt = cached.cachedAt ? Date.parse(cached.cachedAt) : null;
        restoreLeaderboardSnapshot(cached);
        renderLeaderboardFreshness();
        renderLiveStatus();
        return;
      }
      const requestVersion = state.leaderboardRequestVersion + 1;
      const requestScope = state.leaderboardFilter;
      state.leaderboardRequestVersion = requestVersion;
      const response = await apiFetch(
        '/api/leaderboard?limit=50&include_player_id=1&scope=' +
          encodeURIComponent(requestSystem === 'elo' ? 'all' : requestScope) +
          '&system=' +
          encodeURIComponent(requestSystem),
        {
          trackKey: 'leaderboard',
          trackLabel: 'leaderboard',
        },
      );
      if (!response.ok) {
        throw new Error('Could not refresh leaderboard.');
      }
      const payload = await response.json();
      if (
        requestVersion !== state.leaderboardRequestVersion ||
        requestScope !== state.leaderboardFilter ||
        requestSystem !== state.leaderboardSystem
      ) {
        return;
      }
      const items = payload.items || [];
      state.leaderboardSource = 'live';
      state.leaderboardItemsSystem = requestSystem;
      state.leaderboardItemsScope = requestSystem === 'elo' ? 'all' : requestScope;
      renderLeaderboard(items);
      cacheLeaderboard(items, requestSystem);
      renderLeaderboardFreshness();
      renderLiveStatus();
    }

    function predictedScore(prob) {
      const p = prob >= 0.5 ? prob : 1 - prob;
      let loser;
      if (p >= 0.93) loser = 0;
      else if (p >= 0.82) loser = 1;
      else if (p >= 0.70) loser = 2;
      else if (p >= 0.58) loser = 3;
      else loser = 4;
      return prob >= 0.5 ? `5-${loser}` : `${loser}-5`;
    }

    function oddsLabel(prob) {
      const p = Math.max(prob, 1 - prob);
      if (p >= 0.70) return { text: 'Strong Fav', cls: 'badge-accent' };
      if (p >= 0.55) return { text: 'Favorite', cls: 'badge-ok' };
      return { text: 'Even', cls: 'badge-muted' };
    }

    function hasUpsetRisk(prob) {
      const redOff = state.selected.red_offense;
      const blueOff = state.selected.blue_offense;
      if (!redOff || !blueOff || !state.leaderboardItems.length) return false;
      const ri = state.leaderboardItems.find(r => leaderboardPlayerKey(r) === redOff.toLowerCase());
      const bi = state.leaderboardItems.find(r => leaderboardPlayerKey(r) === blueOff.toLowerCase());
      if (!ri || !bi) return false;
      const redPos = Number(ri.position);
      const bluePos = Number(bi.position);
      return (redPos > bluePos && prob > 0.52) || (bluePos > redPos && prob < 0.48);
    }

    function refreshH2H() {
      const redOff = state.selected.red_offense;
      const blueOff = state.selected.blue_offense;
      const redDef = state.selected.red_defense;
      const blueDef = state.selected.blue_defense;
      const card = document.getElementById('h2hCard');
      const toggleRow = document.getElementById('h2hToggleRow');
      if (!redOff || !blueOff) {
        toggleRow.style.display = 'none';
        card.classList.remove('open');
        return;
      }
      toggleRow.style.display = '';
      if (!state.h2hOpen) return;
      card.innerHTML = '<span class="muted">Loading head-to-head...</span>';
      if (state.mode === 'doubles' && redDef && blueDef) {
        const redTeamDisplay = `${redDef} + ${redOff}`;
        const blueTeamDisplay = `${blueDef} + ${blueOff}`;
        const team1 = `${encodeURIComponent(redOff.toLowerCase())},${encodeURIComponent(redDef.toLowerCase())}`;
        const team2 = `${encodeURIComponent(blueOff.toLowerCase())},${encodeURIComponent(blueDef.toLowerCase())}`;
        apiFetch(`/api/team-h2h?team1=${team1}&team2=${team2}`, {
          trackKey: 'h2h',
          trackLabel: 'head-to-head',
        })
          .then(r => r.json())
          .then(data => {
            if (data.matches === 0) {
              card.innerHTML = `<div class='profile-meta' style='margin-bottom:8px;'>Current teams H2H</div>` +
                `<div class='h2h-pair'><div class='kv'><strong>${redTeamDisplay}</strong> vs <strong>${blueTeamDisplay}</strong></div>` +
                `<div class='sub'>No recorded doubles matches for this exact lineup order yet.</div></div>`;
              return;
            }
            const last = data.last_match ? data.last_match.slice(0, 10) : '?';
            card.innerHTML = `<div class='profile-meta' style='margin-bottom:8px;'>Current teams H2H</div>` +
              `<div class='h2h-pair'>` +
              `<div class='kv'><strong>${redTeamDisplay}</strong> ${data.team1_wins}\u2013${data.team2_wins} <strong>${blueTeamDisplay}</strong>${data.draws ? ` (${data.draws}D)` : ''}</div>` +
              `<div class='sub'>${data.matches} match${data.matches === 1 ? '' : 'es'} · last ${last}</div>` +
              `</div>`;
          })
          .catch(() => { card.innerHTML = '<span class="muted">Could not load H2H data.</span>'; });
        return;
      }

      apiFetch(`/api/h2h?p1=${encodeURIComponent(redOff.toLowerCase())}&p2=${encodeURIComponent(blueOff.toLowerCase())}`, {
        trackKey: 'h2h',
        trackLabel: 'head-to-head',
      })
        .then(r => r.json())
        .then(data => {
          if (data.matches === 0) {
            card.innerHTML = '<span class="muted">No recorded matches between these players yet.</span>';
            return;
          }
          const last = data.last_match ? data.last_match.slice(0, 10) : '?';
          card.innerHTML = `<div class='profile-meta' style='margin-bottom:8px;'>Head-to-head</div>` +
            `<div class='h2h-pair'>` +
            `<div class='kv'><strong>${redOff}</strong> ${data.p1_wins}\u2013${data.p2_wins} <strong>${blueOff}</strong>${data.draws ? ` (${data.draws}D)` : ''}</div>` +
            `<div class='sub'>${data.matches} match${data.matches === 1 ? '' : 'es'} · last ${last}</div>` +
            `</div>`;
        })
        .catch(() => { card.innerHTML = '<span class="muted">Could not load H2H data.</span>'; });
    }

    /* exported toggleH2H */
    function toggleH2H() {
      state.h2hOpen = !state.h2hOpen;
      const card = document.getElementById('h2hCard');
      const btn = document.getElementById('h2hToggleBtn');
      card.classList.toggle('open', state.h2hOpen);
      btn.textContent = state.h2hOpen ? 'H2H \u25b4' : 'H2H \u25be';
      if (state.h2hOpen) refreshH2H();
    }

    async function refreshOdds() {
      if (state.offline) {
        return;
      }
      const redOff = state.selected.red_offense;
      const blueOff = state.selected.blue_offense;
      if (!redOff || !blueOff) {
        state.latestOdds = null;
        renderOddsStatus();
        updateScoreHint();
        refreshH2H();
        return;
      }
      renderOddsStatus();
      const params = new URLSearchParams({ red_off: redOff.toLowerCase(), blue_off: blueOff.toLowerCase(), mode: state.mode });
      if (state.mode === 'doubles') {
        if (state.selected.red_defense) params.set('red_def', state.selected.red_defense.toLowerCase());
        if (state.selected.blue_defense) params.set('blue_def', state.selected.blue_defense.toLowerCase());
      }
      try {
        const resp = await apiFetch('/api/odds?' + params.toString(), {
          trackKey: 'odds',
          trackLabel: 'odds',
        });
        if (!resp.ok) {
          state.latestOdds = null;
          renderOddsStatus();
          updateScoreHint();
          return;
        }
        const data = await resp.json();
        const score = predictedScore(data.probability);
        state.latestOdds = { probability: data.probability, ratio: data.ratio, predicted: score };
        renderOddsStatus();
        updateScoreHint();
        refreshH2H();
      } catch {
        state.latestOdds = null;
        renderOddsStatus();
        updateScoreHint();
      }
    }

    async function loadPlayers() {
      const response = await apiFetch('/api/players', {
        trackKey: 'players',
        trackLabel: 'player list',
      });
      if (!response.ok) {
        throw new Error('Could not load players.');
      }
      const payload = await response.json();
      state.players = (payload.items || []).slice().sort((left, right) => left.localeCompare(right));
      renderPlayerButtons();
    }

    async function submitMatch() {
      if (state.isSubmitting) {
        setStatus('Submission already in progress...', 'bad');
        return;
      }

      const writePin = AUTH_MODE === 'clerk' || (window.Clerk && Clerk.session)
        ? 'managed-session'
        : ensureWritePin();
      if (!writePin) {
        setStatus('Enter writer PIN first.', 'bad');
        return;
      }

      let payload;
      try {
        payload = buildPayload();
      } catch (error) {
        setStatus(error.message, 'bad');
        return;
      }

      state.isSubmitting = true;
      // Compares players, not edits, so taps that change nothing still get a suggestion.
      const lineupAtSubmit = JSON.stringify(state.selected);
      const submitBtn = document.getElementById('submitBtn');
      const originalSubmitLabel = submitBtn.textContent;
      submitBtn.disabled = true;
      submitBtn.textContent = 'Submitting...';
      setStatus('Submitting result...');

      try {
        const idempotencyKey = createIdempotencyKey();
        const response = await apiFetch('/api/matches', {
          method: 'POST',
          trackKey: 'submit',
          trackLabel: 'match submit',
          headers: {
            'Content-Type': 'application/json',
            'Idempotency-Key': idempotencyKey,
          },
          body: JSON.stringify(payload),
        });

        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
          setStatus(result.error || 'Submit failed.', 'bad');
          return;
        }

        setStatus('Result submitted. Leaderboard refreshed.', 'ok');
        resetScore();
        if (JSON.stringify(state.selected) === lineupAtSubmit) {
          suggestNextLineup();
        }
        await refreshLeaderboard();
        setStep(2);
      } finally {
        state.isSubmitting = false;
        submitBtn.disabled = false;
        submitBtn.textContent = originalSubmitLabel;
      }
    }

    async function addPlayer() {
      const button = document.getElementById('addPlayerBtn');
      if (button.disabled) return;
      const writePin = AUTH_MODE === 'clerk' || (window.Clerk && Clerk.session)
        ? 'managed-session'
        : ensureWritePin();
      if (!writePin) {
        setAddPlayerStatus('Writer PIN is required to add players.', 'bad');
        return;
      }

      const input = document.getElementById('newPlayerName');
      const name = input.value.trim();
      if (!name) {
        setAddPlayerStatus('Enter a player name.', 'bad');
        return;
      }

      button.disabled = true;
      try {
        setAddPlayerStatus('Adding player...');
        const response = await apiFetch('/api/players', {
          method: 'POST',
          trackKey: 'players',
          trackLabel: 'player add',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ name }),
        });

        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
          setAddPlayerStatus(result.error || 'Could not add player.', 'bad');
          return;
        }

        input.value = '';
        setAddPlayerStatus(`Added ${result.name}.`, 'ok');
        await loadPlayers();
        await refreshPresence();
        await refreshLeaderboard();
      } finally {
        button.disabled = false;
      }
    }

    function createIdempotencyKey() {
      return window.crypto && crypto.randomUUID
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    }

    function invalidatePlayerStatsCache() {
      state.playerStats = null;
      state.playerStatsScope = null;
      state.playerStatsSystem = null;
      state.expandedPlayer = null;
    }

    function storedTeamDisplay(team) {
      const names = Array.isArray(team) ? team : [];
      return (names.length === 2 ? [names[1], names[0]] : names).join(' + ');
    }

    function renderAdminMatches() {
      const container = document.getElementById('adminMatchesList');
      container.replaceChildren();
      for (const match of state.adminMatches) {
        const card = document.createElement('div');
        card.className = 'review-card';
        const title = document.createElement('strong');
        title.textContent = `${storedTeamDisplay(match.team1)} ${match.score1}-${match.score2} ${storedTeamDisplay(match.team2)}`;
        const details = document.createElement('div');
        details.className = 'muted';
        const submitterName = typeof match.submitted_by_display_name === 'string' && match.submitted_by_display_name.trim()
          ? match.submitted_by_display_name.trim()
          : (match.submitted_by || 'unknown');
        details.textContent = `${match.status} · version ${match.version} · ${match.timestamp} · by ${submitterName}`;
        const latestEvent = (match.events || []).slice(-1)[0];
        const audit = document.createElement('div');
        audit.className = 'muted';
        audit.textContent = latestEvent && latestEvent.reason
          ? `Latest reason: ${latestEvent.reason}`
          : 'No correction reason recorded.';
        const button = document.createElement('button');
        button.className = 'btn small';
        button.type = 'button';
        button.textContent = match.status === 'active' ? 'Void match' : 'Restore match';
        button.addEventListener('click', () => {
          changeAdminMatchStatus(match).catch((error) => {
            setAdminMatchesStatus(error.message, 'bad');
          });
        });
        card.append(title, details);
        if (match.tournament_fixture) {
          const link = document.createElement('a');
          link.href = `/tournaments/${encodeURIComponent(match.tournament_fixture.tournament_id)}`;
          link.textContent = `Tournament fixture: ${match.tournament_fixture.fixture_id}`;
          card.append(link);
        }
        card.append(audit, button);
        container.appendChild(card);
      }
    }

    function setAdminMatchesStatus(message, kind = '') {
      const element = document.getElementById('adminMatchesStatus');
      element.textContent = message;
      element.className = `status ${kind}`.trim();
    }

    async function loadAdminMatches(showStatus = true) {
      const response = await apiFetch('/api/admin/matches?limit=30', {
        trackKey: 'admin-matches',
        trackLabel: 'admin matches',
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(payload.error || 'Could not load match corrections.');
      }
      state.adminMatches = payload.items || [];
      renderAdminMatches();
      if (showStatus) setAdminMatchesStatus(`${state.adminMatches.length} matches loaded.`, 'ok');
    }

    async function changeAdminMatchStatus(match) {
      const action = match.status === 'active' ? 'void' : 'restore';
      const reason = window.prompt(`Reason to ${action} this match:`, '');
      if (!reason || reason.trim().length < 3) {
        setAdminMatchesStatus('A reason of at least 3 characters is required.', 'bad');
        return;
      }
      if (!window.confirm(`${action === 'void' ? 'Void' : 'Restore'} this match and recalculate rankings?`)) {
        return;
      }
      const requestId = createIdempotencyKey();
      const response = await apiFetch(`/api/admin/matches/${encodeURIComponent(match.id)}/${action}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Idempotency-Key': requestId,
        },
        body: JSON.stringify({
          reason: reason.trim(),
          expected_version: match.version,
        }),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(payload.error || `Could not ${action} match.`);
      }
      setAdminMatchesStatus(`Match ${action === 'void' ? 'voided' : 'restored'}.`, 'ok');
      invalidatePlayerStatsCache();
      await Promise.all([
        loadAdminMatches(false),
        refreshLeaderboard(),
        fetchLeaderboardStats(),
        loadPlayers(),
      ]);
      refreshH2H();
      refreshOdds();
    }

    function setAdminPlayersStatus(message, kind = '') {
      const element = document.getElementById('adminPlayersStatus');
      element.textContent = message;
      element.className = `status ${kind}`.trim();
    }

    function clearAdminDeletePreview() {
      state.adminDeletePreview = null;
      const previewContainer = document.getElementById('adminPlayerDeletePreview');
      previewContainer.replaceChildren();
      previewContainer.style.display = 'none';
    }

    function renderAdminDeletePreview() {
      const previewContainer = document.getElementById('adminPlayerDeletePreview');
      previewContainer.replaceChildren();
      const preview = state.adminDeletePreview;
      if (!preview) {
        previewContainer.style.display = 'none';
        return;
      }
      previewContainer.style.display = 'block';
      const card = document.createElement('div');
      card.className = 'review-card';

      const heading = document.createElement('strong');
      heading.textContent = `Confirm permanent deletion: ${preview.display_name || preview.player}`;

      const matchSummary = document.createElement('div');
      matchSummary.className = 'muted';
      matchSummary.style.marginTop = '4px';
      matchSummary.textContent =
        `Matches to delete: ${preview.total_matches_to_delete} total ` +
        `(${preview.active_matches_to_delete} active, ${preview.voided_matches_to_delete} voided).`;

      const impactHeading = document.createElement('div');
      impactHeading.className = 'muted';
      impactHeading.style.marginTop = '8px';
      const affected = Array.isArray(preview.affected_players) ? preview.affected_players : [];
      impactHeading.textContent = affected.length
        ? `Remaining players whose ratings will change (${affected.length}):`
        : 'No remaining player ratings will change.';

      card.append(heading, matchSummary, impactHeading);

      if (affected.length) {
        const list = document.createElement('div');
        list.style.display = 'grid';
        list.style.gap = '4px';
        list.style.marginTop = '4px';
        for (const player of affected) {
          const row = document.createElement('div');
          row.className = 'muted';
          const delta = Number(player.level_delta || 0);
          const signed = `${delta >= 0 ? '+' : ''}${delta.toFixed(2)}`;
          row.textContent =
            `${player.display_name || player.name}: ` +
            `${Number(player.current_level).toFixed(2)} \u2192 ` +
            `${Number(player.projected_level).toFixed(2)} (${signed})`;
          list.appendChild(row);
        }
        card.appendChild(list);
      }

      const reasonLabel = document.createElement('label');
      reasonLabel.htmlFor = 'adminDeleteReasonInput';
      reasonLabel.className = 'muted';
      reasonLabel.style.display = 'block';
      reasonLabel.style.marginTop = '10px';
      reasonLabel.textContent = 'Reason for deletion (required, 3-500 characters)';

      const reasonInput = document.createElement('input');
      reasonInput.id = 'adminDeleteReasonInput';
      reasonInput.className = 'token';
      reasonInput.type = 'text';
      reasonInput.maxLength = 500;
      reasonInput.placeholder = 'Reason for deleting this player';
      reasonInput.style.marginTop = '4px';

      const confirmLabel = document.createElement('label');
      confirmLabel.style.display = 'flex';
      confirmLabel.style.alignItems = 'center';
      confirmLabel.style.gap = '8px';
      confirmLabel.style.marginTop = '8px';
      const confirmCheckbox = document.createElement('input');
      confirmCheckbox.id = 'adminDeleteConfirmCheckbox';
      confirmCheckbox.type = 'checkbox';
      const confirmText = document.createElement('span');
      confirmText.className = 'muted';
      confirmText.textContent =
        `I confirm permanent deletion of ${preview.display_name || preview.player} and their match history.`;
      confirmLabel.append(confirmCheckbox, confirmText);

      const actions = document.createElement('div');
      actions.className = 'row';
      actions.style.marginTop = '10px';
      const confirmBtn = document.createElement('button');
      confirmBtn.id = 'adminConfirmDeleteBtn';
      confirmBtn.className = 'btn small primary';
      confirmBtn.type = 'button';
      confirmBtn.textContent = 'Confirm permanent delete';
      confirmBtn.addEventListener('click', () => {
        confirmAdminPlayerDelete(confirmBtn).catch((error) => {
          setAdminPlayersStatus(error.message, 'bad');
        });
      });

      const cancelBtn = document.createElement('button');
      cancelBtn.id = 'adminCancelDeleteBtn';
      cancelBtn.className = 'btn small';
      cancelBtn.type = 'button';
      cancelBtn.textContent = 'Cancel';
      cancelBtn.addEventListener('click', () => {
        clearAdminDeletePreview();
        setAdminPlayersStatus('Player deletion cancelled.');
      });

      actions.append(confirmBtn, cancelBtn);
      card.append(reasonLabel, reasonInput, confirmLabel, actions);
      previewContainer.appendChild(card);
    }

    function renderAdminPlayers() {
      const container = document.getElementById('adminPlayersList');
      container.replaceChildren();
      for (const player of state.adminPlayers) {
        const card = document.createElement('div');
        card.className = 'review-card';

        const title = document.createElement('strong');
        title.textContent = player.display_name || player.name;

        const details = document.createElement('div');
        details.className = 'muted';
        const lastPlayed = player.last_match_at ? String(player.last_match_at).slice(0, 10) : 'Never played';
        const matchWord = player.total_match_count === 1 ? 'match' : 'matches';
        const voidedNote = player.voided_match_count
          ? ` (${player.active_match_count} active, ${player.voided_match_count} voided)`
          : '';
        details.textContent =
          `${player.total_match_count} ${matchWord}${voidedNote} \u00b7 ` +
          `Last played: ${lastPlayed} \u00b7 Level ${Number(player.level).toFixed(2)}`;

        const button = document.createElement('button');
        button.className = 'btn small';
        button.type = 'button';
        button.dataset.playerName = player.name;
        button.textContent = 'Delete player';
        button.addEventListener('click', () => {
          loadAdminPlayerDeletionPreview(player.name).catch((error) => {
            setAdminPlayersStatus(error.message, 'bad');
          });
        });

        card.append(title, details, button);
        container.appendChild(card);
      }
    }

    async function loadAdminPlayers(showStatus = true) {
      const response = await apiFetch('/api/admin/players', {
        trackKey: 'admin-players',
        trackLabel: 'admin players',
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(payload.error || 'Could not load admin players.');
      }
      state.adminPlayers = payload.items || [];
      renderAdminPlayers();
      if (showStatus) setAdminPlayersStatus(`${state.adminPlayers.length} players loaded.`, 'ok');
    }

    async function loadAdminPlayerDeletionPreview(playerName) {
      setAdminPlayersStatus(`Loading deletion impact for ${playerName}...`);
      const response = await apiFetch(
        `/api/admin/players/${encodeURIComponent(playerName)}/deletion-preview`,
        {
          trackKey: 'admin-player-preview',
          trackLabel: 'deletion preview',
        },
      );
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(payload.error || 'Could not load deletion preview.');
      }
      state.adminDeletePreview = payload;
      renderAdminDeletePreview();
      setAdminPlayersStatus(`Review impact for ${payload.display_name || payload.player} before confirming.`);
    }

    async function confirmAdminPlayerDelete(confirmBtn) {
      const preview = state.adminDeletePreview;
      if (!preview) {
        return;
      }
      const reasonInput = document.getElementById('adminDeleteReasonInput');
      const confirmCheckbox = document.getElementById('adminDeleteConfirmCheckbox');
      const reason = reasonInput ? reasonInput.value.trim() : '';
      if (reason.length < 3) {
        setAdminPlayersStatus('A reason of at least 3 characters is required.', 'bad');
        return;
      }
      if (reason.length > 500) {
        setAdminPlayersStatus('Reason must not exceed 500 characters.', 'bad');
        return;
      }
      if (!confirmCheckbox || !confirmCheckbox.checked) {
        setAdminPlayersStatus('Please check the box to confirm permanent deletion.', 'bad');
        return;
      }

      const requestId = createIdempotencyKey();
      confirmBtn.disabled = true;
      try {
        const response = await apiFetch(
          `/api/admin/players/${encodeURIComponent(preview.player)}/delete`,
          {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Idempotency-Key': requestId,
            },
            body: JSON.stringify({
              reason,
              expected_state_hash: preview.expected_state_hash,
            }),
          },
        );
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
          throw new Error(payload.error || 'Could not delete player.');
        }

        const deletedKey = String(payload.player || preview.player).toLowerCase();
        state.lineupVersion += 1;
        for (const slot of Object.keys(state.selected)) {
          if (state.selected[slot] && state.selected[slot].toLowerCase() === deletedKey) {
            state.selected[slot] = null;
          }
        }
        clearAdminDeletePreview();
        const count = Number(payload.deleted_match_count || 0);
        setAdminPlayersStatus(
          `Deleted ${payload.display_name || payload.player} (${count} match${count === 1 ? '' : 'es'} removed).`,
          'ok',
        );
        invalidatePlayerStatsCache();
        await Promise.all([
          loadAdminPlayers(false),
          loadAdminMatches(false),
          refreshLeaderboard(),
          fetchLeaderboardStats(),
          loadPlayers(),
          refreshPresence(),
        ]);
        renderSlots();
        updateSummary();
        updateReview();
        refreshH2H();
        refreshOdds();
      } finally {
        confirmBtn.disabled = false;
      }
    }

    document.getElementById('modeSingles').addEventListener('click', () => setMode('singles'));
    document.getElementById('modeDoubles').addEventListener('click', () => setMode('doubles'));
    document.getElementById('slotRedOff').addEventListener('click', () => tapSlot('red_offense'));
    document.getElementById('slotRedDef').addEventListener('click', () => tapSlot('red_defense'));
    document.getElementById('slotBlueOff').addEventListener('click', () => tapSlot('blue_offense'));
    document.getElementById('slotBlueDef').addEventListener('click', () => tapSlot('blue_defense'));
    document.getElementById('suggestBtn').addEventListener('click', () => suggestLineup().catch((e) => setStatus(e.message, 'bad')));
    document.getElementById('randomBtn').addEventListener('click', () => randomizeLineup().catch((e) => setStatus(e.message, 'bad')));
    document.getElementById('balanceBtn').addEventListener('click', () => balanceTeams().catch((e) => setStatus(e.message, 'bad')));
    document.getElementById('clearBtn').addEventListener('click', clearSelection);
    document.getElementById('systemTrueSkillBtn').addEventListener('click', () => setLeaderboardSystem('trueskill'));
    document.getElementById('systemEloBtn').addEventListener('click', () => setLeaderboardSystem('elo'));
    document.getElementById('sortTotalBtn').addEventListener('click', () => setLeaderboardSort('total'));
    document.getElementById('sortAtkBtn').addEventListener('click', () => setLeaderboardSort('offense'));
    document.getElementById('sortDefBtn').addEventListener('click', () => setLeaderboardSort('defense'));
    document.getElementById('sortFormBtn').addEventListener('click', () => setLeaderboardSort('form'));
    document.getElementById('sortStreakBtn').addEventListener('click', () => setLeaderboardSort('streak'));
    document.getElementById('sortImprovedBtn').addEventListener('click', () => setLeaderboardSort('improved'));
    document.getElementById('filterAllBtn').addEventListener('click', () => setLeaderboardFilter('all'));
    document.getElementById('filterThisQuarterBtn').addEventListener('click', () => setLeaderboardFilter('this_quarter'));
    document.getElementById('filterThisMonthBtn').addEventListener('click', () => setLeaderboardFilter('this_month'));
    document.getElementById('filterThisWeekBtn').addEventListener('click', () => setLeaderboardFilter('this_week'));
    document.getElementById('addPlayerBtn').addEventListener('click', () => addPlayer().catch((e) => setAddPlayerStatus(e.message, 'bad')));
    document.getElementById('newPlayerName').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        addPlayer().catch((err) => setAddPlayerStatus(err.message, 'bad'));
      }
    });
    document.getElementById('nextBtn').addEventListener('click', () => setStep(state.step + 1));
    document.getElementById('backBtn').addEventListener('click', () => setStep(state.step - 1));
    document.getElementById('submitBtn').addEventListener('click', () => submitMatch().catch((e) => setStatus(e.message, 'bad')));
    stepButtons[1].addEventListener('click', () => setStep(1));
    stepButtons[2].addEventListener('click', () => setStep(2));
    stepButtons[3].addEventListener('click', () => setStep(3));
    stepButtons[4].addEventListener('click', () => setStep(4));
    matchEntryNavBtn.addEventListener('click', () => setStep(state.step || 1));
    adminNavBtn.addEventListener('click', showAdminView);
    tournamentNavBtn.addEventListener('click', showTournamentView);
    document.getElementById('tournamentExitBtn').addEventListener('click', () => setStep(1));
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && state.step === 2) {
        refreshPresenceInBackground();
      }
    });
    document.getElementById('adminTabMatchesBtn').addEventListener('click', () => setAdminTab('matches'));
    document.getElementById('adminTabPlayersBtn').addEventListener('click', () => setAdminTab('players'));

    const readPinInput = document.getElementById('readPin');
    const writePinInput = document.getElementById('writePin');
    const savedReadPin = getStoredReadPin();
    const savedWritePin = getStoredWritePin();
    if (savedReadPin) {
      readPinInput.value = savedReadPin;
    }
    if (savedWritePin) {
      writePinInput.value = savedWritePin;
    }
    readPinInput.addEventListener('input', () => {
      persistReadPin(readPinInput.value);
    });
    writePinInput.addEventListener('input', () => {
      persistWritePin(writePinInput.value);
    });

    function setAdminVisibility(isAdmin) {
      state.isAdmin = isAdmin;
      adminNavBtn.style.display = isAdmin ? 'inline-block' : 'none';
      if (!isAdmin && adminMatchesSection.classList.contains('active')) {
        setStep(1);
      }
    }

    async function refreshManagedIdentity(refreshAdminMatches = false) {
      const identityResponse = await apiFetch('/api/auth/me', {
        allowOffline: true,
      });
      if (!identityResponse.ok) {
        setAdminVisibility(false);
        tournamentNavBtn.hidden = AUTH_MODE === 'clerk' || Boolean(window.Clerk && Clerk.session);
        if (tournamentNavBtn.hidden && tournamentsSection.classList.contains('active')) setStep(1);
        return;
      }
      const identity = await identityResponse.json();
      const isAdmin = identity.role === 'admin';
      tournamentNavBtn.hidden = identity.role !== 'operator' && !isAdmin;
      if (tournamentNavBtn.hidden && tournamentsSection.classList.contains('active')) setStep(1);
      const becameAdmin = isAdmin && !state.isAdmin;
      setAdminVisibility(isAdmin);
      if ((refreshAdminMatches || becameAdmin) && isAdmin) {
        await loadAdminMatches();
      }
    }

    async function initializeManagedAuth() {
      if (AUTH_MODE === 'legacy') {
        return { proceed: true };
      }
      const managedAuthPanel = document.getElementById('managedAuthPanel');
      const status = document.getElementById('managedAuthStatus');
      const clerkSignInNode = document.getElementById('clerkSignIn');
      const clerkUserButtonNode = document.getElementById('clerkUserButton');
      const returnPath = `${window.location.pathname}${window.location.search}`;
      let mountedAuthUi = null;
      let activeSessionId = null;
      const sessionKeyFor = (session) => (session ? (session.id || 'active') : null);
      const mountSignedInUi = () => {
        if (mountedAuthUi === 'signed-in') {
          return;
        }
        if (clerkSignInNode) {
          if (mountedAuthUi === 'signed-out' && typeof Clerk.unmountSignIn === 'function') {
            Clerk.unmountSignIn(clerkSignInNode);
          }
          clerkSignInNode.replaceChildren();
        }
        if (clerkUserButtonNode) {
          Clerk.mountUserButton(clerkUserButtonNode, {
            afterSignOutUrl: '/login',
          });
        }
        mountedAuthUi = 'signed-in';
        status.textContent = 'Signed in with managed identity.';
      };
      const mountHybridSignedOutUi = () => {
        if (mountedAuthUi === 'signed-out') {
          return;
        }
        if (clerkUserButtonNode) {
          if (mountedAuthUi === 'signed-in' && typeof Clerk.unmountUserButton === 'function') {
            Clerk.unmountUserButton(clerkUserButtonNode);
          }
          clerkUserButtonNode.replaceChildren();
        }
        if (clerkSignInNode) {
          Clerk.mountSignIn(clerkSignInNode, {
            fallbackRedirectUrl: returnPath,
            signUpFallbackRedirectUrl: returnPath,
          });
        }
        mountedAuthUi = 'signed-out';
        status.textContent = 'Sign in, or use transition PINs below.';
      };
      managedAuthPanel.style.display = '';
      document.getElementById('legacyAuthPanel').style.display =
        AUTH_MODE === 'hybrid' ? '' : 'none';
      if (!window.Clerk) {
        throw new Error('Managed sign-in failed to load.');
      }
      await Clerk.load({ ui: { ClerkUI: window.__internal_ClerkUICtor } });
      if (AUTH_MODE === 'clerk' && !Clerk.isSignedIn) {
        window.location.replace(`/login?next=${encodeURIComponent(returnPath)}`);
        return { proceed: false };
      }
      if (Clerk.isSignedIn) {
        activeSessionId = sessionKeyFor(Clerk.session || { id: 'active' });
        mountSignedInUi();
        if (AUTH_MODE === 'clerk') {
          appContent.style.display = '';
          stickyBar.style.display = '';
          document.body.classList.remove('strict-auth-pending');
        }
        await refreshManagedIdentity(true);
      } else {
        mountHybridSignedOutUi();
      }

      if (AUTH_MODE === 'clerk' || AUTH_MODE === 'hybrid') {
        Clerk.addListener(async ({ session }) => {
          if (!session && AUTH_MODE === 'clerk') {
            window.location.replace('/login?next=/phone');
            return;
          }
          if (AUTH_MODE === 'hybrid') {
            if (session) {
              const nextSessionId = sessionKeyFor(session);
              const sessionChanged = nextSessionId !== activeSessionId;
              activeSessionId = nextSessionId;
              mountSignedInUi();
              if (sessionChanged) {
                await refreshManagedIdentity(true);
              }
            } else {
              if (mountedAuthUi === 'signed-out' && activeSessionId === null) {
                return;
              }
              activeSessionId = null;
              setAdminVisibility(false);
              tournamentNavBtn.hidden = false;
              if (tournamentsSection.classList.contains('active')) setStep(1);
              mountHybridSignedOutUi();
            }
          }
        });
      }

      if (AUTH_MODE === 'hybrid' && !Clerk.isSignedIn) {
        return { proceed: true };
      }
      return { proceed: true };
    }

    window.addEventListener('load', async () => {
      let authResult = { proceed: true };
      try {
        authResult = await initializeManagedAuth();
      } catch (error) {
        setStatus(error.message, 'bad');
        if (AUTH_MODE === 'clerk') {
          window.location.replace('/login?next=/phone');
          return;
        }
      }
      if (!authResult.proceed) {
        return;
      }
      setMode('singles');
      seedInitialFreshness();
      startFreshnessTicker();
      renderScoreButtons();
      renderSlots();
      updateSummary();
      updateReview();
      updateScoreHint();
      setLeaderboardFilter('all');
      loadPlayers()
        .then(() => refreshPresence())
        .catch((e) => {
          if (!state.offline) {
            setStatus(e.message, 'bad');
          }
        });
      startHealthMonitor();
    });
