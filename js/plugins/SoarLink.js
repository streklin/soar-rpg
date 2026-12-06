//=============================================================================
// RPG Maker MZ/MV Plugin - SoarLink.js
//=============================================================================

/*:
 * @target MZ
 * @plugindesc Establishes a communication pipe and sends perception grid (radius 2 / 5x5), visible interactive events, and text window state to the Soar Cognitive Architecture via Python SML.
 * @author Antigravity
 *
 * @param Host
 * @text Bridge Host
 * @type string
 * @desc WebSocket URL for the Soar Python bridge
 * @default ws://127.0.0.1:9009
 *
 * @param AutoConnect
 * @text Auto Connect
 * @type boolean
 * @desc Automatically establish connection to the Soar bridge when the game boots
 * @default true
 *
 * @param ReconnectInterval
 * @text Reconnect Interval (ms)
 * @type number
 * @desc Milliseconds to wait before attempting to reconnect if disconnected
 * @default 3000
 *
 * @param PerceptionRadius
 * @text Perception Radius
 * @type number
 * @desc Tile radius for perception grid (2 = 5x5 grid, 1 = 3x3 grid)
 * @default 2
 *
 * @param AutoSendGrid
 * @text Auto Send Grid on Move
 * @type boolean
 * @desc Send perception grid update when active character moves or environment state changes
 * @default true
 *
 * @help SoarLink.js
 *
 * This plugin sets up the communication pipe between RPG Maker and the Soar
 * Cognitive Architecture via Python SML.
 *
 * Perception Data (Radius 2 / 5x5):
 * - Extracted centered around the active character ($gamePlayer).
 * - Cells from dx, dy in [-2, 2] evaluated as passable / unreachable / impassable
 *   (unreachable = walkable tile the player can't currently get to from where they stand).
 * - Visible interactive events within the 5x5 grid (id, name, note, x, y, dx, dy).
 * - Text window state (open/closed, speaker name, displayed text).
 * - Sent to Python SML to populate Soar's input-link.
 *
 * Script Call & Console API:
 *   SoarLink.isConnected()         - Returns true if connected to the Soar bridge
 *   SoarLink.connect()             - Manually initiates connection
 *   SoarLink.disconnect()          - Closes connection cleanly
 *   SoarLink.ping()                - Sends ping and logs round-trip latency
 *   SoarLink.sendGridUpdate()      - Scans and sends the 5x5 grid + events + text state
 *   SoarLink.getPerceptionGrid(r)  - Returns perception state object for radius r
 *   SoarLink.send(type, data)      - Sends custom envelope to Soar bridge
 *   SoarLink.on(type, callback)    - Registers listener for bridge messages
 */

if (window._SoarLinkLoaded) {
    console.warn("[SoarLink] Script already loaded; skipping redundant execution.");
} else {
    window._SoarLinkLoaded = true;

    (() => {
        "use strict";

        const pluginName = "SoarLink";
        const parameters = (typeof PluginManager !== "undefined" && PluginManager.parameters) ? PluginManager.parameters(pluginName) : {};
        const defaultHost = String(parameters["Host"] || "ws://127.0.0.1:9009");
        const autoConnect = String(parameters["AutoConnect"] !== undefined ? parameters["AutoConnect"] : "true") === "true";
        const reconnectInterval = Number(parameters["ReconnectInterval"] || 3000);
        const perceptionRadius = Number(parameters["PerceptionRadius"] || 2);
        const autoSendGrid = String(parameters["AutoSendGrid"] !== undefined ? parameters["AutoSendGrid"] : "true") === "true";

        class SoarLinkManager {
            constructor() {
                this.host = defaultHost;
                this.radius = perceptionRadius;
                this.ws = null;
                this.reconnectTimer = null;
                this.listeners = new Map();
                this.isConnecting = false;
                this.soarAgentReady = false;
                this.agentName = null;
                this.lastSentPos = { x: null, y: null };
                this.lastSentSignature = null;
                this.activeTextSnapshot = { text: "", speaker: "" };
                this.commandQueue = [];

                this._setupInternalHandlers();
            }

            _setupInternalHandlers() {
                this.on("handshake_ack", (payload) => {
                    this.soarAgentReady = payload.soar_initialized;
                    this.agentName = payload.agent_name;
                    console.info(`%c[SoarLink] Handshake OK! Soar Agent: '${this.agentName}', Initialized: ${this.soarAgentReady}`, "color: #4CAF50; font-weight: bold; font-size: 13px;");
                    
                    // Send initial grid if map is already active
                    if (window.$gameMap && window.$gamePlayer && autoSendGrid) {
                        this.sendGridUpdate();
                    }
                });

                this.on("pong", (payload) => {
                    const now = Date.now();
                    const roundTrip = payload.client_timestamp ? (now - payload.client_timestamp) : "N/A";
                    console.info(`%c[SoarLink] Pong received! Round-trip latency: ${roundTrip} ms`, "color: #2196F3; font-weight: bold;");
                });

                this.on("grid_ack", (payload) => {
                    const ts = new Date().toISOString();
                    const impTag = payload.important ? "[IMPORTANT] " : "";
                    console.info(`%c[${ts}] [SoarLink] ${impTag}[INPUT ACK] Step #${payload.step_id || '?'}, Center: [${payload.center.x}, ${payload.center.y}], Events: ${payload.events_count || 0}`, payload.important ? "color: #FF5722; font-weight: bold;" : "color: #8BC34A;");
                    if (payload.event_transitions) {
                        for (const ev of (payload.event_transitions.first_time_seen || [])) {
                            console.info(`%c[${ts}] [SoarLink] [IMPORTANT] [INPUT] Event seen for the FIRST TIME: '${ev.name}' at [${ev.x}, ${ev.y}]`, "color: #FF5722; font-weight: bold;");
                        }
                        for (const ev of (payload.event_transitions.lost_sight || [])) {
                            console.info(`%c[${ts}] [SoarLink] [IMPORTANT] [INPUT] Lost sight of event: '${ev.name}' last at [${ev.x}, ${ev.y}]`, "color: #FF9800; font-weight: bold;");
                        }
                    }
                });

                this.on("agent_command", (payload) => {
                    this.executeOrQueueCommand(payload);
                });
            }

            isConnected() {
                return this.ws !== null && this.ws.readyState === WebSocket.OPEN;
            }

            connect(url = this.host) {
                if (this.isConnected() || this.isConnecting) {
                    return;
                }

                this.host = url;
                this.isConnecting = true;
                console.info(`%c[SoarLink] Connecting to Soar bridge at ${this.host}...`, "color: #FF9800; font-weight: bold;");

                try {
                    this.ws = new WebSocket(this.host);
                } catch (err) {
                    console.error(`[SoarLink] Error creating WebSocket for ${this.host}:`, err);
                    this.isConnecting = false;
                    this._scheduleReconnect();
                    return;
                }

                this.ws.onopen = () => {
                    this.isConnecting = false;
                    console.info(`%c[SoarLink] Connected to Soar bridge at ${this.host}`, "color: #4CAF50; font-weight: bold; font-size: 13px;");
                    if (this.reconnectTimer) {
                        clearTimeout(this.reconnectTimer);
                        this.reconnectTimer = null;
                    }

                    // Send Handshake
                    this.send("handshake", {
                        client: "RPGMakerMZ",
                        version: "1.4.0",
                        radius: this.radius
                    });
                };

                this.ws.onmessage = (event) => {
                    try {
                        const data = JSON.parse(event.data);
                        const msgType = data.type;
                        const payload = data.payload || {};

                        if (this.listeners.has(msgType)) {
                            for (const callback of this.listeners.get(msgType)) {
                                try {
                                    callback(payload, data);
                                } catch (cbErr) {
                                    console.error(`[SoarLink] Error in listener for '${msgType}':`, cbErr);
                                }
                            }
                        }
                    } catch (parseErr) {
                        console.warn("[SoarLink] Received invalid JSON message:", event.data);
                    }
                };

                this.ws.onerror = (event) => {
                    // Suppress excessive error logs during polling/waiting for server
                };

                this.ws.onclose = (event) => {
                    this.ws = null;
                    this.isConnecting = false;
                    this.soarAgentReady = false;
                    this._scheduleReconnect();
                };
            }

            disconnect() {
                if (this.reconnectTimer) {
                    clearTimeout(this.reconnectTimer);
                    this.reconnectTimer = null;
                }
                if (this.ws) {
                    this.ws.close();
                    this.ws = null;
                }
                this.isConnecting = false;
                this.soarAgentReady = false;
                console.info("[SoarLink] Disconnected from Soar bridge.");
            }

            _scheduleReconnect() {
                if (this.reconnectTimer) return;
                this.reconnectTimer = setTimeout(() => {
                    this.reconnectTimer = null;
                    if (!this.isConnected()) {
                        this.connect();
                    }
                }, reconnectInterval);
            }

            send(type, payload = {}) {
                if (!this.isConnected()) {
                    return false;
                }

                const envelope = {
                    type: type,
                    timestamp: Date.now(),
                    payload: payload
                };

                this.ws.send(JSON.stringify(envelope));
                return true;
            }

            ping() {
                return this.send("ping", {});
            }

            on(type, callback) {
                if (!this.listeners.has(type)) {
                    this.listeners.set(type, new Set());
                }
                this.listeners.get(type).add(callback);
            }

            off(type, callback) {
                if (this.listeners.has(type)) {
                    this.listeners.get(type).delete(callback);
                }
            }

            // =========================================================================
            // Radius-2 (5x5) Perception Grid, Interactive Events, & Text Window
            // =========================================================================

            isTilePassable(x, y) {
                if (!window.$gameMap || !window.$gameMap.isValid(x, y)) {
                    return false;
                }

                // A tile is passable if it allows passage in at least one direction
                const canPassMap = [2, 4, 6, 8].some(d => window.$gameMap.isPassable(x, y, d));
                if (!canPassMap) {
                    return false;
                }

                // Check collision with normal priority events (NPCs / solid obstacles)
                const events = window.$gameMap.eventsXyNt(x, y);
                if (events && events.some(e => e.isNormalPriority())) {
                    return false;
                }

                return true;
            }

            // Can the player step from (x, y) in direction d? Mirrors Game_CharacterBase.canPass()
            // but ignores through / debug-through (holding Ctrl in playtest), so reachability
            // reflects the real map rather than the debug walk-through-walls mode.
            canPlayerStep(x, y, d) {
                const map = window.$gameMap;
                const player = window.$gamePlayer;
                const x2 = map.roundXWithDirection(x, d);
                const y2 = map.roundYWithDirection(y, d);
                return (
                    map.isValid(x2, y2) &&
                    player.isMapPassable(x, y, d) &&
                    !player.isCollidedWithCharacters(x2, y2)
                );
            }

            // Everything that can change reachability without the map changing: player position
            // and each event's position, page, priority, through flag, and erased state.
            _reachabilitySignature() {
                const map = window.$gameMap;
                const player = window.$gamePlayer;
                const evSig = map.events().map(e =>
                    `${e.eventId()}:${e.x},${e.y},${e._pageIndex},${e.isNormalPriority() ? 1 : 0},${e.isThrough() ? 1 : 0},${e._erased ? 1 : 0}`
                ).join("|");
                return `${map.mapId()}#${player.x},${player.y}#${evSig}`;
            }

            // Flood-fills the whole map from the player's tile. The whole map (not just the
            // perception window) is searched, because a cell in the window may only be reachable
            // by a path that leaves the window. Cached until _reachabilitySignature() changes.
            getReachableTiles() {
                const map = window.$gameMap;
                const player = window.$gamePlayer;
                const sig = this._reachabilitySignature();
                if (this._reachableCache && this._reachableCache.sig === sig) {
                    return this._reachableCache.tiles;
                }

                const width = map.width();
                const key = (x, y) => y * width + x;
                const tiles = new Set([key(player.x, player.y)]);
                const queue = [[player.x, player.y]];
                for (let i = 0; i < queue.length; i++) {
                    const [x, y] = queue[i];
                    for (const d of [2, 4, 6, 8]) {
                        if (!this.canPlayerStep(x, y, d)) continue;
                        const nx = map.roundXWithDirection(x, d);
                        const ny = map.roundYWithDirection(y, d);
                        const k = key(nx, ny);
                        if (!tiles.has(k)) {
                            tiles.add(k);
                            queue.push([nx, ny]);
                        }
                    }
                }

                const result = { has: (x, y) => tiles.has(key(x, y)) };
                this._reachableCache = { sig: sig, tiles: result };
                return result;
            }

            isEventInteractive(event) {
                if (!event || event._erased || event._pageIndex < 0) {
                    return false;
                }
                // Trigger: 0 = Action Button, 1 = Player Touch, 2 = Event Touch
                if (typeof event.isTriggerIn === "function" && !event.isTriggerIn([0, 1, 2])) {
                    return false;
                }
                const list = typeof event.list === "function" ? event.list() : null;
                // In RPG Maker, an empty event page still has a single end-of-list command {code: 0}
                return Array.isArray(list) && list.length > 1;
            }

            // Should the agent perceive this event? Interactive events, plus events that block
            // movement even when their active page has no commands (e.g. a closed door, whose
            // "open" page only activates once its switch is pressed).
            isEventPerceivable(event) {
                if (!event || event._erased || event._pageIndex < 0) {
                    return false;
                }
                if (event.isNormalPriority() && !event.isThrough()) {
                    return true;
                }
                return this.isEventInteractive(event);
            }

            // Can the player get to (touch) an event at (x, y) from where they stand? True when the
            // event's own tile is reachable (e.g. an opened door the player can walk through), or
            // when a reachable neighbouring tile has no wall between it and the event, so the
            // player can walk into it. An event seen through a closed door or past a wall is not.
            isEventReachable(x, y, reachable) {
                const map = window.$gameMap;
                const player = window.$gamePlayer;
                if (reachable.has(x, y)) {
                    return true;
                }
                // direction from the neighbour towards the event: 2 down, 4 left, 6 right, 8 up
                const neighbours = [[x, y - 1, 2], [x - 1, y, 6], [x + 1, y, 4], [x, y + 1, 8]];
                return neighbours.some(([nx, ny, d]) =>
                    map.isValid(nx, ny) && reachable.has(nx, ny) && player.isMapPassable(nx, ny, d)
                );
            }

            getVisibleInteractiveEvents(radius = this.radius) {
                if (!window.$gamePlayer || !window.$gameMap) {
                    return [];
                }

                const centerX = window.$gamePlayer.x;
                const centerY = window.$gamePlayer.y;
                const visibleEvents = [];
                const reachable = this.getReachableTiles();

                for (let dy = -radius; dy <= radius; dy++) {
                    for (let dx = -radius; dx <= radius; dx++) {
                        const tx = window.$gameMap.roundX(centerX + dx);
                        const ty = window.$gameMap.roundY(centerY + dy);
                        if (!window.$gameMap.isValid(tx, ty)) {
                            continue;
                        }

                        const eventsAtTile = window.$gameMap.eventsXy(tx, ty);
                        for (const ev of eventsAtTile) {
                            if (this.isEventPerceivable(ev)) {
                                const dataEv = typeof ev.event === "function" ? ev.event() : null;
                                visibleEvents.push({
                                    id: ev.eventId(),
                                    name: (dataEv && dataEv.name) ? String(dataEv.name) : `Event_${ev.eventId()}`,
                                    note: (dataEv && dataEv.note) ? String(dataEv.note) : "",
                                    x: tx,
                                    y: ty,
                                    dx: dx,
                                    dy: dy,
                                    trigger: ev._trigger,
                                    reachable: this.isEventReachable(tx, ty, reachable)
                                });
                            }
                        }
                    }
                }

                return visibleEvents;
            }

            getTextWindowState() {
                let isOpen = false;
                let text = "";
                let speaker = "";

                const scene = (typeof SceneManager !== "undefined") ? SceneManager._scene : null;
                const msgWindow = scene && scene._messageWindow ? scene._messageWindow : null;

                if (window.$gameMessage && window.$gameMessage.hasText()) {
                    isOpen = true;
                    text = window.$gameMessage.allText();
                    speaker = window.$gameMessage.speakerName ? window.$gameMessage.speakerName() : "";
                    this.activeTextSnapshot.text = text;
                    this.activeTextSnapshot.speaker = speaker;
                } else if (msgWindow && typeof msgWindow.isOpen === "function" && msgWindow.isOpen() && !msgWindow.isClosing()) {
                    isOpen = true;
                    text = this.activeTextSnapshot.text || (msgWindow._textState ? msgWindow._textState.text : "");
                    speaker = this.activeTextSnapshot.speaker || (window.$gameMessage && window.$gameMessage.speakerName ? window.$gameMessage.speakerName() : "");
                } else {
                    isOpen = false;
                    this.activeTextSnapshot.text = "";
                    this.activeTextSnapshot.speaker = "";
                }

                return {
                    status: isOpen ? "open" : "closed",
                    speaker: isOpen ? String(speaker || "") : "",
                    text: isOpen ? String(text || "").replace(/\r?\n/g, " ").trim() : ""
                };
            }

            getPerceptionGrid(radius = this.radius) {
                if (!window.$gamePlayer || !window.$gameMap) {
                    return null;
                }

                const centerX = window.$gamePlayer.x;
                const centerY = window.$gamePlayer.y;
                const grid = {};
                const reachable = this.getReachableTiles();

                for (let dy = -radius; dy <= radius; dy++) {
                    for (let dx = -radius; dx <= radius; dx++) {
                        const tx = window.$gameMap.roundX(centerX + dx);
                        const ty = window.$gameMap.roundY(centerY + dy);
                        // passable    - the player can walk here from where they stand
                        // unreachable - walkable tile, but cut off (behind a wall, closed door, ...)
                        // impassable  - wall, off-map, or blocked by an event
                        let content;
                        if (!this.isTilePassable(tx, ty)) {
                            content = "impassable";
                        } else if (reachable.has(tx, ty) || (dx === 0 && dy === 0)) {
                            content = "passable";
                        } else {
                            content = "unreachable";
                        }
                        grid[`${dx},${dy}`] = content;
                    }
                }

                const events = this.getVisibleInteractiveEvents(radius);
                const textWindow = this.getTextWindowState();
                const isMoving = Boolean(
                    window.$gamePlayer.isMoving() ||
                    (window.$gameTemp && typeof window.$gameTemp.isDestinationValid === "function" && window.$gameTemp.isDestinationValid())
                );

                // Party leader's health (monsters damage it, potions restore it)
                const leader = (window.$gameParty && typeof window.$gameParty.leader === "function")
                    ? window.$gameParty.leader() : null;
                const health = leader ? { hp: leader.hp, max_hp: leader.mhp } : null;

                return {
                    radius: radius,
                    center: { x: centerX, y: centerY },
                    is_moving: isMoving,
                    grid: grid,
                    events: events,
                    text_window: textWindow,
                    health: health,
                    // true once the game has ended (Scene_Gameover: the chest was opened, or the party died)
                    game_over: this.gameOver === true
                };
            }

            get3x3Grid() {
                return this.getPerceptionGrid(1);
            }

            get5x5Grid() {
                return this.getPerceptionGrid(2);
            }

            _computeStateSignature(gridData) {
                if (!gridData) return "";
                const evSig = (gridData.events || []).map(e => `${e.id}:${e.name}@${e.x},${e.y}`).join("|");
                const tw = gridData.text_window || { status: "closed", speaker: "", text: "" };
                const twSig = `${tw.status}:${tw.speaker}:${tw.text}`;
                const movingSig = gridData.is_moving ? "moving" : "stopped";
                // Include the grid so a door opening (cells turning reachable) is sent even if the player hasn't moved.
                const gridSig = Object.keys(gridData.grid || {}).sort().map(k => `${k}=${gridData.grid[k]}`).join(";");
                // Include health so taking damage / drinking a potion is sent even if nothing else changed.
                const hpSig = gridData.health ? `${gridData.health.hp}/${gridData.health.max_hp}` : "";
                return `${gridData.center.x},${gridData.center.y}#${movingSig}#${evSig}#${twSig}#${gridSig}#${hpSig}`;
            }

            sendGridUpdate() {
                if (!this.isConnected()) {
                    return false;
                }

                const gridData = this.getPerceptionGrid();
                if (!gridData) {
                    return false;
                }

                this.lastSentPos.x = gridData.center.x;
                this.lastSentPos.y = gridData.center.y;
                this.lastSentSignature = this._computeStateSignature(gridData);

                return this.send("grid_update", gridData);
            }

            checkAndSendGridOnMove() {
                if (!autoSendGrid || !this.isConnected()) {
                    return;
                }

                if (!window.$gamePlayer || !window.$gameMap) {
                    return;
                }

                const gridData = this.getPerceptionGrid();
                if (!gridData) {
                    return;
                }

                const currentSig = this._computeStateSignature(gridData);
                if (currentSig !== this.lastSentSignature) {
                    this.lastSentPos.x = gridData.center.x;
                    this.lastSentPos.y = gridData.center.y;
                    this.lastSentSignature = currentSig;
                    this.send("grid_update", gridData);
                }
            }

            // =========================================================================
            // Output Link Command Execution
            // =========================================================================

            executeOrQueueCommand(payload) {
                if (!payload || !payload.command) return;

                const cmd = String(payload.command).toLowerCase();

                // Immediate commands: move_to, locate/teleport, advance-text/dismiss-text, interact
                if (
                    cmd === "move_to" ||
                    cmd === "move-to" ||
                    cmd === "locate" ||
                    cmd === "teleport" ||
                    cmd === "advance-text" ||
                    cmd === "advance_text" ||
                    cmd === "dismiss-text" ||
                    cmd === "dismiss_text"
                ) {
                    this._dispatchCommand(payload);
                } else if (!window.$gamePlayer || window.$gamePlayer.isMoving()) {
                    this.commandQueue.push(payload);
                } else {
                    this._dispatchCommand(payload);
                }
            }

            processCommandQueue() {
                if (this.commandQueue.length === 0) return;
                if (!window.$gamePlayer || window.$gamePlayer.isMoving()) return;
                // Wait until the player reaches their destination before executing queued directional steps
                if (window.$gameTemp && window.$gameTemp.isDestinationValid()) return;

                const nextCmd = this.commandQueue.shift();
                this._dispatchCommand(nextCmd);
            }

            _dispatchCommand(payload) {
                if (!payload || !payload.command || !window.$gamePlayer) {
                    return;
                }

                const ts = new Date().toISOString();
                console.info(`%c[${ts}] [SoarLink] [OUTPUT] >>> Executing Soar Agent Command: ${JSON.stringify(payload)}`, "color: #9C27B0; font-weight: bold; font-size: 13px;");

                const cmd = String(payload.command).toLowerCase();

                // 1. Directional Move command (step in direction 2, 4, 6, 8)
                if (cmd === "move" || cmd === "step") {
                    if (window.$gameTemp && typeof window.$gameTemp.clearDestination === "function") {
                        window.$gameTemp.clearDestination();
                    }

                    const dirStr = String(payload.direction || "").toLowerCase();
                    let d = 0;
                    if (dirStr === "left" || dirStr === "west" || dirStr === "4") d = 4;
                    else if (dirStr === "right" || dirStr === "east" || dirStr === "6") d = 6;
                    else if (dirStr === "up" || dirStr === "north" || dirStr === "8") d = 8;
                    else if (dirStr === "down" || dirStr === "south" || dirStr === "2") d = 2;

                    if (d > 0) {
                        console.info(`%c[SoarLink] Moving player straight: direction ${d} (${dirStr})`, "color: #4CAF50; font-weight: bold;");
                        window.$gamePlayer.moveStraight(d);
                    } else {
                        console.warn(`[SoarLink] Unknown move direction: '${payload.direction}'`);
                    }
                }
                // 2. Position Move-To command (uses RPG Maker MZ pathfinding, identical to interface mouse/touch click)
                else if (cmd === "move_to" || cmd === "move-to") {
                    const targetX = Number(payload.x);
                    const targetY = Number(payload.y);
                    if (!isNaN(targetX) && !isNaN(targetY)) {
                        console.info(`%c[SoarLink] Pathfinding player to [${targetX}, ${targetY}] via $gameTemp.setDestination`, "color: #4CAF50; font-weight: bold;");
                        if (window.$gameTemp && typeof window.$gameTemp.setDestination === "function") {
                            window.$gameTemp.setDestination(targetX, targetY);
                        } else {
                            console.warn("[SoarLink] $gameTemp.setDestination unavailable, falling back to $gamePlayer.locate.");
                            window.$gamePlayer.locate(targetX, targetY);
                        }
                    } else {
                        console.warn(`[SoarLink] Invalid coordinates for move-to: x=${payload.x}, y=${payload.y}`);
                    }
                }
                // 3. Teleport / Locate command (Instant repositioning without pathfinding)
                else if (cmd === "locate" || cmd === "teleport") {
                    const targetX = Number(payload.x);
                    const targetY = Number(payload.y);
                    if (!isNaN(targetX) && !isNaN(targetY)) {
                        if (window.$gameTemp && typeof window.$gameTemp.clearDestination === "function") {
                            window.$gameTemp.clearDestination();
                        }
                        console.info(`%c[SoarLink] Teleporting player to [${targetX}, ${targetY}] via $gamePlayer.locate`, "color: #4CAF50; font-weight: bold;");
                        window.$gamePlayer.locate(targetX, targetY);
                    } else {
                        console.warn(`[SoarLink] Invalid coordinates for teleport: x=${payload.x}, y=${payload.y}`);
                    }
                }
                // 4. Advance / Dismiss Text Window command
                else if (cmd === "advance-text" || cmd === "advance_text" || cmd === "dismiss-text" || cmd === "dismiss_text") {
                    const scene = (typeof SceneManager !== "undefined") ? SceneManager._scene : null;
                    const msgWindow = scene && scene._messageWindow ? scene._messageWindow : null;
                    if (msgWindow && (msgWindow.isOpen() || (window.$gameMessage && window.$gameMessage.hasText()))) {
                        console.info("%c[SoarLink] Advancing / dismissing active text window.", "color: #4CAF50; font-weight: bold;");
                        msgWindow._showFast = true;
                        msgWindow._waitCount = 0;
                        msgWindow.pause = false;
                        if (typeof msgWindow.terminateMessage === "function") {
                            msgWindow.terminateMessage();
                        }
                    } else {
                        console.info("[SoarLink] advance-text received, but no active text window is open.");
                    }
                }
                // 5. Interact with Event command
                else if (cmd === "interact" || cmd === "action" || cmd === "trigger") {
                    console.info("%c[SoarLink] Triggering event interaction...", "color: #4CAF50; font-weight: bold;");
                    if (payload.x !== undefined && payload.y !== undefined) {
                        const tx = Number(payload.x);
                        const ty = Number(payload.y);
                        const dx = tx - window.$gamePlayer.x;
                        const dy = ty - window.$gamePlayer.y;
                        if (Math.abs(dx) + Math.abs(dy) <= 1) {
                            if (dx === -1) window.$gamePlayer.setDirection(4);
                            else if (dx === 1) window.$gamePlayer.setDirection(6);
                            else if (dy === -1) window.$gamePlayer.setDirection(8);
                            else if (dy === 1) window.$gamePlayer.setDirection(2);

                            const events = window.$gameMap ? window.$gameMap.eventsXy(tx, ty) : [];
                            for (const ev of events) {
                                if (this.isEventInteractive(ev)) {
                                    ev.start();
                                    return;
                                }
                            }
                        } else {
                            // If not yet adjacent, walk toward the event via setDestination
                            if (window.$gameTemp && typeof window.$gameTemp.setDestination === "function") {
                                window.$gameTemp.setDestination(tx, ty);
                                return;
                            }
                        }
                    }

                    // Default interaction: check current tile and tile in front of player
                    window.$gamePlayer.checkEventTriggerHere([0, 1, 2]);
                    if (window.$gameMap && window.$gameMap.setupStartingEvent()) {
                        return;
                    }
                    window.$gamePlayer.checkEventTriggerThere([0, 1, 2]);
                    if (window.$gameMap && window.$gameMap.setupStartingEvent()) {
                        return;
                    }
                } else {
                    console.warn(`[SoarLink] Unhandled agent command type: '${cmd}'`);
                }
            }

            // Developer helper functions
            move(direction) {
                this.executeOrQueueCommand({ command: "move", direction: direction });
            }

            moveTo(x, y) {
                this.executeOrQueueCommand({ command: "move-to", x: x, y: y });
            }

            teleport(x, y) {
                this.executeOrQueueCommand({ command: "teleport", x: x, y: y });
            }

            interact(x, y) {
                this.executeOrQueueCommand({ command: "interact", x: x, y: y });
            }

            advanceText() {
                this.executeOrQueueCommand({ command: "advance-text" });
            }
        }

        // Singleton instance
        window.SoarLink = new SoarLinkManager();

        // 1. Hook into Scene_Boot start
        if (typeof Scene_Boot !== "undefined" && Scene_Boot.prototype) {
            const _Scene_Boot_start = Scene_Boot.prototype.start;
            Scene_Boot.prototype.start = function() {
                _Scene_Boot_start.apply(this, arguments);
                if (autoConnect) {
                    window.SoarLink.connect();
                }
            };
        }

        // 2. Hook into Scene_Map start (ensures connection and initial grid update when map loads)
        if (typeof Scene_Map !== "undefined" && Scene_Map.prototype) {
            const _Scene_Map_start = Scene_Map.prototype.start;
            Scene_Map.prototype.start = function() {
                _Scene_Map_start.apply(this, arguments);
                window.SoarLink.gameOver = false;
                if (!window.SoarLink.isConnected()) {
                    window.SoarLink.connect();
                } else {
                    window.SoarLink.sendGridUpdate();
                }
            };
        }

        // 2b. Game Over (opening the chest runs Game Over; so does the party dying). Nothing else is
        // sent once the map scene is gone, so send one last update flagged game_over, which tells the
        // agent the game has ended and the bridge to run the agent itself until it has explained.
        if (typeof Scene_Gameover !== "undefined" && Scene_Gameover.prototype) {
            const _Scene_Gameover_start = Scene_Gameover.prototype.start;
            Scene_Gameover.prototype.start = function() {
                _Scene_Gameover_start.apply(this, arguments);
                window.SoarLink.gameOver = true;
                window.SoarLink.sendGridUpdate();
            };
        }

        // 3. Hook into Window_Message to capture text snapshots and immediately report dialogue changes
        if (typeof Window_Message !== "undefined" && Window_Message.prototype) {
            const _Window_Message_startMessage = Window_Message.prototype.startMessage;
            Window_Message.prototype.startMessage = function() {
                if (window.$gameMessage) {
                    window.SoarLink.activeTextSnapshot.text = window.$gameMessage.allText();
                    window.SoarLink.activeTextSnapshot.speaker = window.$gameMessage.speakerName ? window.$gameMessage.speakerName() : "";
                }
                _Window_Message_startMessage.apply(this, arguments);
                window.SoarLink.checkAndSendGridOnMove();
            };

            const _Window_Message_terminateMessage = Window_Message.prototype.terminateMessage;
            Window_Message.prototype.terminateMessage = function() {
                _Window_Message_terminateMessage.apply(this, arguments);
                window.SoarLink.activeTextSnapshot.text = "";
                window.SoarLink.activeTextSnapshot.speaker = "";
                window.SoarLink.checkAndSendGridOnMove();
            };
        }

        // 4. Hook into Game_Player update (checks every frame for position, event, or text changes)
        if (typeof Game_Player !== "undefined" && Game_Player.prototype) {
            const _Game_Player_update = Game_Player.prototype.update;
            Game_Player.prototype.update = function(sceneActive) {
                _Game_Player_update.apply(this, arguments);
                window.SoarLink.processCommandQueue();
                window.SoarLink.checkAndSendGridOnMove();
            };

            const _Game_Player_locate = Game_Player.prototype.locate;
            Game_Player.prototype.locate = function(x, y) {
                _Game_Player_locate.apply(this, arguments);
                window.SoarLink.checkAndSendGridOnMove();
            };

            const _Game_Player_increaseSteps = Game_Player.prototype.increaseSteps;
            Game_Player.prototype.increaseSteps = function() {
                _Game_Player_increaseSteps.apply(this, arguments);
                window.SoarLink.checkAndSendGridOnMove();
            };

            // RPG Maker's A* (findDirectionTo, used by move-to via setDestination) stops expanding
            // paths after searchLimit() steps, 12 by default. Soar can target any reachable tile on the
            // map, so a detour longer than 12 steps (around a long wall, out of a dead end) would leave
            // the player stuck short of the target. No path can be longer than the number of tiles, so
            // width * height guarantees any reachable target is found; the search never expands more
            // than the reachable tiles, which is cheap on our small, fixed-size maps (17x13 = 221).
            Game_Player.prototype.searchLimit = function() {
                const map = window.$gameMap;
                return map ? Math.max(12, map.width() * map.height()) : 12;
            };
        }

        // 5. Auto-connect immediately if autoConnect is enabled
        if (autoConnect) {
            window.SoarLink.connect();
        }

        console.info(`%c[SoarLink] Loaded successfully. Host: ${defaultHost}, Radius: ${perceptionRadius}, AutoConnect: ${autoConnect}`, "color: #00bcd4; font-weight: bold;");
    })();
}
