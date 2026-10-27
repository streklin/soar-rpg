//=============================================================================
// RPG Maker MZ/MV Plugin - SoarLink.js
//=============================================================================

/*:
 * @target MZ
 * @plugindesc Establishes a communication pipe and sends perception grid (radius 2 / 5x5) to the Soar Cognitive Architecture via Python SML.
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
 * @desc Send perception grid update when active character moves
 * @default true
 *
 * @help SoarLink.js
 *
 * This plugin sets up the communication pipe between RPG Maker and the Soar
 * Cognitive Architecture via Python SML.
 *
 * Perception Grid (Radius 2 / 5x5):
 * - Extracted centered around the active character ($gamePlayer).
 * - Cells from dx, dy in [-2, 2] evaluated for passable / impassable status.
 * - Sent to Python SML to populate Soar's input-link (Eaters grid topology).
 *
 * Script Call & Console API:
 *   SoarLink.isConnected()         - Returns true if connected to the Soar bridge
 *   SoarLink.connect()             - Manually initiates connection
 *   SoarLink.disconnect()          - Closes connection cleanly
 *   SoarLink.ping()                - Sends ping and logs round-trip latency
 *   SoarLink.sendGridUpdate()      - Scans and sends the 5x5 grid around active character
 *   SoarLink.getPerceptionGrid(r)  - Returns perception grid object for radius r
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
                    console.info(`%c[SoarLink] Grid acknowledged by Soar SML (Step #${payload.step_id || '?'}, Center: [${payload.center.x}, ${payload.center.y}])`, "color: #8BC34A;");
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
                        version: "1.3.0",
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
            // Radius-2 (5x5) Perception Grid Extraction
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

            getPerceptionGrid(radius = this.radius) {
                if (!window.$gamePlayer || !window.$gameMap) {
                    return null;
                }

                const centerX = window.$gamePlayer.x;
                const centerY = window.$gamePlayer.y;
                const grid = {};

                for (let dy = -radius; dy <= radius; dy++) {
                    for (let dx = -radius; dx <= radius; dx++) {
                        const tx = window.$gameMap.roundX(centerX + dx);
                        const ty = window.$gameMap.roundY(centerY + dy);
                        const passable = this.isTilePassable(tx, ty);
                        grid[`${dx},${dy}`] = passable ? "passable" : "impassable";
                    }
                }

                return {
                    radius: radius,
                    center: { x: centerX, y: centerY },
                    grid: grid
                };
            }

            get3x3Grid() {
                return this.getPerceptionGrid(1);
            }

            get5x5Grid() {
                return this.getPerceptionGrid(2);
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

                return this.send("grid_update", gridData);
            }

            checkAndSendGridOnMove() {
                if (!autoSendGrid || !this.isConnected()) {
                    return;
                }

                if (!window.$gamePlayer) {
                    return;
                }

                if (this.lastSentPos.x !== window.$gamePlayer.x || this.lastSentPos.y !== window.$gamePlayer.y) {
                    this.sendGridUpdate();
                }
            }

            // =========================================================================
            // Output Link Command Execution
            // =========================================================================

            executeOrQueueCommand(payload) {
                if (!payload || !payload.command) return;

                const cmd = String(payload.command).toLowerCase();

                // move_to / move-to sets destination directly (same as a user clicking on a tile in the interface)
                // Instant relocate/teleport also dispatches immediately. Directional moves queue if moving.
                if (cmd === "move_to" || cmd === "move-to" || cmd === "locate" || cmd === "teleport") {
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

                console.info(`%c[SoarLink] >>> Executing Soar Agent Command: ${JSON.stringify(payload)}`, "color: #9C27B0; font-weight: bold; font-size: 13px;");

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
                if (!window.SoarLink.isConnected()) {
                    window.SoarLink.connect();
                } else {
                    window.SoarLink.sendGridUpdate();
                }
            };
        }

        // 3. Hook into Game_Player update (checks every frame for position changes)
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
        }

        // 4. Auto-connect immediately if autoConnect is enabled
        if (autoConnect) {
            window.SoarLink.connect();
        }

        console.info(`%c[SoarLink] Loaded successfully. Host: ${defaultHost}, Radius: ${perceptionRadius}, AutoConnect: ${autoConnect}`, "color: #00bcd4; font-weight: bold;");
    })();
}
