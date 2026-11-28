
"use strict";

class TodoistApp {

    constructor() {

        this.sessionId = crypto.randomUUID();
        this.totalTokens = 0;
        this.isProcessing = false;
        this.isLoadingTasks = false;
        this.settingsReady = false;
        this.tasksRequestId = 0;

        this.previousTasks = null;
        this.notifications = [];
        this.selectedMaterials = {document: null, meeting: null};
        this.materialRequests = {document: 0, meeting: 0};
        this.proposedRequestId = 0;
        this.proposedLoaded = false;
        this.telegramGroups = [];
        this.telegramRequestId = 0;
        this.telegramLoading = false;
        this.telegramTimer = null;
        this.telegramSnapshot = null;
        this.activeView = "tasks";

        this.priorityLabels = {
            1: "P4 · Обычный",
            2: "P3 · Средний",
            3: "P2 · Высокий",
            4: "P1 · Максимальный"
        };

        this.elements = {
            connectionStatus: document.getElementById("connection-status"),
            modelName: document.getElementById("model-name"),
            chatMessages: document.getElementById("chat-messages"),
            chatForm: document.getElementById("chat-form"),
            messageInput: document.getElementById("message-input"),
            sendButton: document.getElementById("send-button"),
            resetChat: document.getElementById("reset-chat"),
            typingIndicator: document.getElementById("typing-indicator"),
            usageInfo: document.getElementById("usage-info"),
            tasksList: document.getElementById("tasks-list"),
            tasksCount: document.getElementById("tasks-count"),
            refreshTasks: document.getElementById("refresh-tasks"),
            syncStatus: document.getElementById("sync-status"),
            notificationsList: document.getElementById("notifications-list"),
            settingsForm: document.getElementById("settings-form"),
            settingsStatus: document.getElementById("settings-status"),
            mcpUrl: document.getElementById("mcp-url"),
            mcpToken: document.getElementById("mcp-token"),
            todoistToken: document.getElementById("todoist-token"),
            telegramToken: document.getElementById("telegram-token"),
            telegramGroup: document.getElementById("telegram-group"),
            telegramChat: document.getElementById("telegram-chat"),
            telegramRefresh: document.getElementById("refresh-telegram"),
            saveSettings: document.querySelector(
                "#settings-form button[type='submit']"
            )
        };

        this.greeting = (
            "Здравствуйте! Я помогу вам управлять задачами в Todoist, " +
            "работать с документами, совещаниями и Telegram. " +
            "Чем могу помочь?"
        );
    }

    async init() {

        this.bindEvents();
        this.bindKnowledgeEvents();
        this.bindTelegramEvents();
        this.resetLocalChat();
        this.updateControls();

        await Promise.all([
            this.checkHealth(),
            this.loadTasks(),
            this.loadSettings()
        ]);
    }

    // ==========================================
    // Работа с FastAPI
    // ==========================================

    async request(url, method = "GET", body = null) {

        const options = {method, cache: "no-store"};
        if (body instanceof FormData) {
            // Браузер сам задаёт multipart boundary.
            options.body = body;
        } else if (body !== null) {
            options.headers = {"Content-Type": "application/json"};
            options.body = JSON.stringify(body);
        }

        const response = await fetch(url, options);

        let data;

        try {
            data = await response.json();
        } catch {
            throw new Error("Некорректный ответ сервера");
        }

        if (!response.ok) {

            const detail =
                typeof data.detail === "string"
                    ? data.detail
                    : `Ошибка HTTP ${response.status}`;

            throw new Error(detail);
        }

        return data;
    }

    async checkHealth() {

        const status = this.elements.connectionStatus;

        try {

            const data = await this.request("/api/health");

            if (data.status !== "ok") {
                throw new Error("Сервер недоступен");
            }

            status.textContent = "Сервер подключён";
            status.classList.remove("offline");
            status.classList.add("online");

            this.elements.modelName.textContent =
                data.model || "GPT-6 Luna";

        } catch {

            status.textContent = "Нет подключения";
            status.classList.remove("online");
            status.classList.add("offline");
        }
    }

    // ==========================================
    // Обработчики событий
    // ==========================================

    bindEvents() {

        document.querySelectorAll(".nav-button")
            .forEach(button => {

                button.addEventListener("click", () => {
                    this.showView(button.dataset.view);
                });
            });

        this.elements.chatForm.addEventListener(
            "submit",
            async event => {

                event.preventDefault();
                await this.sendMessage();
            }
        );

        this.elements.messageInput.addEventListener(
            "keydown",
            event => {

                if (
                    event.key === "Enter" &&
                    !event.shiftKey &&
                    !event.isComposing
                ) {

                    event.preventDefault();

                    if (!this.isProcessing) {
                        this.elements.chatForm.requestSubmit();
                    }
                }
            }
        );

        this.elements.refreshTasks.addEventListener(
            "click",
            async () => {
                await this.loadTasks();
            }
        );

        this.elements.resetChat.addEventListener(
            "click",
            async () => {
                await this.resetConversation();
            }
        );

        this.elements.settingsForm.addEventListener(
            "submit",
            async event => {

                event.preventDefault();
                await this.saveSettings();
            }
        );
    }

    showView(viewName, refreshProposed = true) {

        this.activeView = viewName;
        if (this.telegramTimer !== null) {
            clearInterval(this.telegramTimer);
            this.telegramTimer = null;
        }
        ++this.telegramRequestId;
        this.telegramLoading = false;

        document.querySelectorAll(".view")
            .forEach(view => {
                view.hidden = true;
            });

        const selectedView = document.getElementById(
            `${viewName}-view`
        );

        if (selectedView) {
            selectedView.hidden = false;
        }

        document.querySelectorAll(".nav-button")
            .forEach(button => {

                button.classList.toggle(
                    "active",
                    button.dataset.view === viewName
                );
            });

        if (viewName === "tasks") {
            this.scrollChat();
        } else if (viewName === "telegram") {
            this.telegramSnapshot = null;
            void this.loadTelegram();
            this.telegramTimer = setInterval(() => {
                if (!document.hidden && !this.telegramLoading) {
                    void this.loadTelegram();
                }
            }, 5000);
        } else if (viewName === "documents") {
            void this.loadMaterials("document");
        } else if (viewName === "meetings") {
            void this.loadMaterials("meeting");
        } else if (viewName === "proposed-tasks" && refreshProposed &&
            (!this.isProcessing || !this.proposedLoaded)) {
            void this.loadProposedTasks();
        }
    }

    // ==========================================
    // Управление состоянием интерфейса
    // ==========================================

    updateControls() {

        const busy = this.isProcessing;

        this.elements.sendButton.disabled = busy;
        this.elements.messageInput.disabled = busy;
        this.elements.resetChat.disabled = busy;

        this.elements.refreshTasks.disabled =
            busy || this.isLoadingTasks;

        const settingsDisabled =
            busy || !this.settingsReady;

        this.elements.mcpUrl.disabled =
            settingsDisabled;

        this.elements.mcpToken.disabled =
            settingsDisabled;

        this.elements.todoistToken.disabled =
            settingsDisabled;

        this.elements.telegramToken.disabled = settingsDisabled;
        this.elements.telegramChat.disabled = busy || !this.elements.telegramGroup.value;
        this.elements.saveSettings.disabled =
            settingsDisabled;

        document.querySelectorAll(
            "#documents-view button, #documents-view input, " +
            "#meetings-view button, #meetings-view input, " +
            "#proposed-tasks-view button, #proposed-tasks-view input, " +
            "#proposed-tasks-view textarea, #proposed-tasks-view select"
        ).forEach(control => { control.disabled = busy; });
    }

    setProcessing(value, mode = "chat") {

        this.isProcessing = value;

        this.updateControls();

        this.elements.typingIndicator.hidden =
            !value || mode !== "chat";

        this.elements.sendButton.textContent =
            value && mode === "chat"
                ? "Обработка..."
                : "Отправить";

        this.elements.saveSettings.textContent =
            value && mode === "settings"
                ? "Проверка подключения..."
                : "Сохранить настройки";

        this.scrollChat();
    }

    // ==========================================
    // Работа с AI-чатом
    // ==========================================

    async sendMessage() {

        if (this.isProcessing) {
            return;
        }

        const message =
            this.elements.messageInput.value.trim();

        if (!message) {
            return;
        }

        this.addMessage("user", message);

        this.elements.messageInput.value = "";

        this.setProcessing(true);

        try {

            const data = await this.request(
                "/api/chat",
                "POST",
                {
                    session_id: this.sessionId,
                    message: message
                }
            );

            this.addMessage(
                "assistant",
                data.answer
            );

            this.updateUsage(data.usage);

        } catch (error) {

            this.addMessage(
                "error",
                error.message
            );

            this.addNotification(
                "Ошибка AI-ассистента",
                error.message,
                "error"
            );

        } finally {

            await this.loadTasks();

            this.setProcessing(false);

            this.elements.messageInput.focus();
        }
    }

    addMessage(role, content) {

        const message = this.createElement(
            "div",
            `message ${role}`
        );

        const authorNames = {
            user: "Вы",
            assistant: "AI-ассистент",
            error: "Ошибка"
        };

        const author = this.createElement(
            "div",
            "message-author",
            authorNames[role] || role
        );

        const messageContent = this.createElement(
            "div",
            "message-content"
        );

        if (role === "assistant") {

            this.renderFormattedText(
                messageContent,
                content
            );

        } else {

            messageContent.textContent = content;
        }

        message.append(
            author,
            messageContent
        );

        this.elements.chatMessages.appendChild(message);

        this.scrollChat();
    }

    renderFormattedText(container, text) {

        const parts = String(text).split(
            /(\*\*[\s\S]+?\*\*)/g
        );

        parts.forEach(part => {

            if (
                part.startsWith("**") &&
                part.endsWith("**")
            ) {

                const strong =
                    document.createElement("strong");

                strong.textContent =
                    part.slice(2, -2);

                container.appendChild(strong);

            } else {

                container.appendChild(
                    document.createTextNode(part)
                );
            }
        });
    }

    scrollChat() {

        const container =
            this.elements.chatMessages;

        container.scrollTop =
            container.scrollHeight;
    }

    updateUsage(usage) {

        if (!usage) {
            return;
        }

        this.totalTokens += Number(
            usage.total_tokens || 0
        );

        this.elements.usageInfo.textContent =
            `Последний запрос: ${
                usage.total_tokens || 0
            } токенов · Всего за чат: ${
                this.totalTokens.toLocaleString("ru-RU")
            }`;
    }

    resetLocalChat() {

        this.totalTokens = 0;

        this.elements.chatMessages.replaceChildren();

        this.elements.messageInput.value = "";

        this.elements.usageInfo.textContent =
            "Использовано токенов: 0";

        this.addMessage(
            "assistant",
            this.greeting
        );
    }

    async resetConversation() {

        if (this.isProcessing) {
            return;
        }

        this.setProcessing(true, "reset");

        try {

            await this.request(
                "/api/chat/reset",
                "POST",
                {
                    session_id: this.sessionId
                }
            );

            this.sessionId = crypto.randomUUID();

            this.resetLocalChat();

        } catch (error) {

            this.addMessage(
                "error",
                error.message
            );

        } finally {

            this.setProcessing(false);
        }
    }

    // ==========================================
    // Настройки подключения
    // ==========================================

    async loadSettings() {

        this.settingsReady = false;

        this.updateControls();

        this.showSettingsStatus(
            "Загрузка настроек..."
        );

        try {

            const data = await this.request(
                "/api/settings"
            );

            this.renderSettings(data);

            this.settingsReady = true;

            this.showSettingsStatus(
                "Токены хранятся на сервере. " +
                "Оставьте поля пустыми, если не хотите " +
                "изменять существующие токены."
            );

        } catch (error) {

            this.showSettingsStatus(
                error.message,
                "error"
            );

        } finally {

            this.updateControls();
        }
    }

    renderSettings(settings) {

        this.elements.mcpUrl.value =
            settings.mcp_server_url || "";

        this.elements.mcpToken.value = "";

        this.elements.todoistToken.value = "";

        this.elements.mcpToken.placeholder =
            settings.mcp_token_configured
                ? "Токен настроен. Введите новый для замены"
                : "Введите MCP API Token";

        this.elements.todoistToken.placeholder =
            settings.todoist_token_configured
                ? "Токен настроен. Введите новый для замены"
                : "Введите Todoist API Token";

        this.elements.telegramToken.value = "";
        this.elements.telegramToken.placeholder =
            settings.telegram_token_configured
                ? "Токен настроен. Введите новый для замены"
                : "Введите Telegram Bot Token";
    }

    showSettingsStatus(message, type = "info") {

        const element =
            this.elements.settingsStatus;

        const colors = {
            info: "#64748b",
            success: "#15803d",
            error: "#dc2626"
        };

        element.textContent = message;

        element.style.color =
            colors[type] || colors.info;

        element.style.whiteSpace = "pre-wrap";
    }

    async saveSettings() {

        if (
            this.isProcessing ||
            !this.settingsReady
        ) {
            return;
        }

        const settings = {

            mcp_server_url:
                this.elements.mcpUrl.value.trim(),

            mcp_api_token:
                this.elements.mcpToken.value.trim(),

            todoist_api_token:
                this.elements.todoistToken.value.trim(),

            telegram_bot_token:
                this.elements.telegramToken.value.trim()
        };

        this.setProcessing(true, "settings");

        this.showSettingsStatus(
            "Проверяем подключения к MCP, Todoist и Telegram..."
        );

        try {

            const data = await this.request(
                "/api/settings",
                "PUT",
                settings
            );

            if (!data.success) {
                throw new Error(
                    "Не удалось сохранить настройки"
                );
            }

            this.renderSettings(data.settings);

            const connections = data.connections || {};
            const mcp = connections.mcp || {};
            const todoist = connections.todoist || {};
            const telegram = connections.telegram || {};
            const telegramStatus = telegram.configured
                ? `Telegram: подключён${telegram.username ? " · @" + telegram.username : ""}.` +
                  (telegram.can_read_all_group_messages === false
                      ? " Внимание: бот не получает все сообщения группы." : "")
                : "Telegram: не настроен.";

            this.showSettingsStatus(
                data.message + "\n\n" +
                `MCP: подключён. Инструментов: ${
                    mcp.tools_count ?? "—"
                }.\n` +
                `Todoist: подключён. Активных задач: ${
                    todoist.active_tasks ?? "—"
                }.\n` + telegramStatus,
                "success"
            );

            if (data.changed) {

                // Новый аккаунт или токен:
                // очищаем данные предыдущего подключения.

                this.sessionId = crypto.randomUUID();

                this.resetLocalChat();

                this.previousTasks = null;

                this.notifications = [];

                this.renderNotifications();

                this.elements.tasksList.replaceChildren();

                this.elements.tasksCount.textContent =
                    "Загрузка задач...";

                this.elements.tasksList.appendChild(
                    this.createElement(
                        "div",
                        "empty-state",
                        "Загрузка задач..."
                    )
                );

                await this.loadTasks();

                await this.checkHealth();
            }

            this.addNotification(
                "Настройки подключения",
                data.message,
                "success"
            );

        } catch (error) {

            this.showSettingsStatus(
                error.message,
                "error"
            );

        } finally {

            // Не оставляем введённые секреты
            // в полях формы после запроса.

            this.elements.mcpToken.value = "";

            this.elements.todoistToken.value = "";
            this.elements.telegramToken.value = "";

            this.setProcessing(false);
        }
    }

    // ==========================================
    // Получение задач Todoist
    // ==========================================

    async loadTasks() {

        const requestId = ++this.tasksRequestId;

        this.isLoadingTasks = true;

        this.updateControls();

        this.elements.syncStatus.textContent =
            "Синхронизация...";

        try {

            const data = await this.request(
                "/api/tasks"
            );

            // Игнорируем устаревшие ответы,
            // если уже отправлен новый запрос.

            if (requestId !== this.tasksRequestId) {
                return;
            }

            const tasks = data.tasks || [];

            this.detectTaskChanges(tasks);

            this.renderTasks(tasks);

            this.previousTasks = tasks.map(
                task => ({ ...task })
            );

            const time = new Date()
                .toLocaleTimeString("ru-RU");

            this.elements.syncStatus.textContent =
                `Обновлено: ${time}`;

        } catch (error) {

            if (requestId !== this.tasksRequestId) {
                return;
            }

            this.elements.syncStatus.textContent =
                "Ошибка синхронизации";

            if (this.previousTasks === null) {

                this.elements.tasksList.replaceChildren();

                this.elements.tasksList.appendChild(
                    this.createElement(
                        "div",
                        "empty-state",
                        error.message
                    )
                );
            }

            this.addNotification(
                "Ошибка синхронизации",
                error.message,
                "error"
            );

        } finally {

            if (requestId === this.tasksRequestId) {

                this.isLoadingTasks = false;

                this.updateControls();
            }
        }
    }

    renderTasks(tasks) {

        const container =
            this.elements.tasksList;

        container.replaceChildren();

        const activeCount = tasks.filter(
            task => task.status === "active"
        ).length;

        const completedCount = tasks.filter(
            task => task.status === "completed"
        ).length;

        this.elements.tasksCount.textContent =
            `Активных: ${activeCount} · ` +
            `Выполнено за 30 дней: ${completedCount}`;

        if (tasks.length === 0) {

            container.appendChild(
                this.createElement(
                    "div",
                    "empty-state",
                    "У вас нет задач"
                )
            );

            return;
        }

        const sortedTasks = [...tasks].sort((a, b) => {

            const aCompleted =
                a.status === "completed";

            const bCompleted =
                b.status === "completed";

            if (aCompleted !== bCompleted) {
                return aCompleted ? 1 : -1;
            }

            const aDate =
                a.due_date || "9999-12-31";

            const bDate =
                b.due_date || "9999-12-31";

            return aDate.localeCompare(bDate)
                || b.priority - a.priority;
        });

        sortedTasks.forEach(task => {

            container.appendChild(
                this.createTaskCard(task)
            );
        });
    }

    createTaskCard(task) {

        const priority = [1, 2, 3, 4].includes(
            Number(task.priority)
        ) ? Number(task.priority) : 1;

        const completed =
            task.status === "completed";

        const card = this.createElement(
            "article",
            `task-card priority-${priority}`
        );

        if (completed) {
            card.classList.add("completed");
        }

        card.appendChild(
            this.createElement(
                "h3",
                "task-title",
                task.content
            )
        );

        if (task.description) {

            card.appendChild(
                this.createElement(
                    "div",
                    "task-description",
                    task.description
                )
            );
        }

        const date = this.createElement(
            "div",
            "task-date",
            task.due_date
                ? `Срок: ${this.formatDate(task.due_date)}`
                : "Срок не установлен"
        );

        if (
            task.due_date &&
            !completed &&
            this.isOverdue(task.due_date)
        ) {

            date.classList.add("overdue");

            date.textContent += " · Просрочено";
        }

        card.appendChild(date);

        if (completed && task.completed_at) {

            const completedDate =
                new Date(task.completed_at);

            if (!Number.isNaN(completedDate.getTime())) {

                card.appendChild(
                    this.createElement(
                        "div",
                        "task-date",
                        "Выполнено: " +
                        completedDate.toLocaleString("ru-RU")
                    )
                );
            }
        }

        const meta = this.createElement(
            "div",
            "task-meta"
        );

        const priorityBadge = this.createElement(
            "span",
            `priority-badge priority-${priority}`,
            this.priorityLabels[priority]
        );

        const status = this.createElement(
            "span",
            "task-status",
            completed ? "Выполнена" : "Активная"
        );

        meta.append(priorityBadge, status);

        card.appendChild(meta);

        return card;
    }

    formatDate(dateString) {

        const parts = dateString
            .slice(0, 10)
            .split("-");

        if (parts.length !== 3) {
            return dateString;
        }

        const [year, month, day] = parts;

        return `${day}.${month}.${year}`;
    }

    isOverdue(dateString) {

        const today = new Date();

        const year = today.getFullYear();

        const month = String(
            today.getMonth() + 1
        ).padStart(2, "0");

        const day = String(
            today.getDate()
        ).padStart(2, "0");

        const todayString =
            `${year}-${month}-${day}`;

        return dateString.slice(0, 10)
            < todayString;
    }

    // ==========================================
    // Уведомления
    // ==========================================

    detectTaskChanges(tasks) {

        if (this.previousTasks === null) {
            return;
        }

        const previous = new Map(
            this.previousTasks.map(
                task => [task.id, task]
            )
        );

        const current = new Map(
            tasks.map(
                task => [task.id, task]
            )
        );

        tasks.forEach(task => {

            const oldTask = previous.get(task.id);

            if (!oldTask) {

                const title =
                    task.status === "completed"
                        ? "Выполненная задача появилась в списке"
                        : "Новая задача в списке";

                this.addNotification(
                    title,
                    task.content,
                    "success"
                );

                return;
            }

            if (
                oldTask.status === "active" &&
                task.status === "completed"
            ) {

                this.addNotification(
                    "Задача выполнена",
                    task.content,
                    "success"
                );

                return;
            }

            if (
                oldTask.status === "completed" &&
                task.status === "active"
            ) {

                this.addNotification(
                    "Задача возвращена в работу",
                    task.content,
                    "info"
                );

                return;
            }

            const changes = [];

            if (oldTask.content !== task.content) {

                changes.push(
                    `Название: ${oldTask.content} → ${task.content}`
                );
            }

            if (
                oldTask.description !== task.description
            ) {
                changes.push("Описание изменено");
            }

            if (
                oldTask.due_date !== task.due_date
            ) {

                const oldDate = oldTask.due_date
                    ? this.formatDate(oldTask.due_date)
                    : "Не установлен";

                const newDate = task.due_date
                    ? this.formatDate(task.due_date)
                    : "Не установлен";

                changes.push(
                    `Срок: ${oldDate} → ${newDate}`
                );
            }

            if (
                oldTask.priority !== task.priority
            ) {

                changes.push(
                    "Приоритет: " +
                    this.priorityLabels[oldTask.priority] +
                    " → " +
                    this.priorityLabels[task.priority]
                );
            }

            if (
                oldTask.completed_at !== task.completed_at &&
                oldTask.status === "completed" &&
                task.status === "completed"
            ) {
                changes.push("Дата завершения изменена");
            }

            if (changes.length > 0) {

                this.addNotification(
                    "Задача изменена",
                    task.content + "\n" +
                    changes.join("\n"),
                    "success"
                );
            }
        });

        this.previousTasks.forEach(task => {

            if (!current.has(task.id)) {

                this.addNotification(
                    "Задача больше не отображается",
                    task.content,
                    "info"
                );
            }
        });
    }

    addNotification(title, message, type = "info") {

        this.notifications.unshift({

            title: title,

            message: message,

            type: type,

            time: new Date().toLocaleString("ru-RU")
        });

        this.notifications =
            this.notifications.slice(0, 50);

        this.renderNotifications();
    }

    renderNotifications() {

        const container =
            this.elements.notificationsList;

        container.replaceChildren();

        if (this.notifications.length === 0) {

            container.appendChild(
                this.createElement(
                    "div",
                    "empty-state",
                    "Пока нет уведомлений"
                )
            );

            return;
        }

        this.notifications.forEach(notification => {

            const item = this.createElement(
                "div",
                `notification-item ${notification.type}`
            );

            const title = this.createElement(
                "div",
                "notification-title",
                notification.title
            );

            const message = this.createElement(
                "div",
                "notification-message",
                notification.message
            );

            message.style.whiteSpace = "pre-wrap";
            message.style.overflowWrap = "anywhere";

            const time = this.createElement(
                "div",
                "notification-time",
                notification.time
            );

            item.append(title, message, time);

            container.appendChild(item);
        });
    }

    // ==========================================
    // Документы и совещания
    // ==========================================

    bindKnowledgeEvents() {
        for (const kind of ["document", "meeting"]) {
            const plural = `${kind}s`;
            const el = id => document.getElementById(id);
            el(`${kind}-upload-form`).addEventListener("submit", event => {
                event.preventDefault();
                void this.uploadMaterial(kind);
            });
            el(`refresh-${plural}`).addEventListener("click", () => {
                void this.loadMaterials(kind);
            });
            el(`close-${kind}-preview`).addEventListener("click", () => {
                this.selectedMaterials[kind] = null;
                el(`${kind}-preview`).hidden = true;
            });
            el(`extract-${kind}-tasks`).addEventListener("click", () => {
                const id = this.selectedMaterials[kind];
                if (id) void this.extractTasks(kind, id);
            });
        }
        document.getElementById("create-document-chat")
            .addEventListener("click", () => {
                if (this.isProcessing) return;
                this.showView("tasks");
                if (!this.elements.messageInput.value.trim()) {
                    this.elements.messageInput.value = "Создай документ на основе ";
                }
                this.elements.messageInput.focus();
            });
        document.getElementById("refresh-proposed-tasks")
            .addEventListener("click", () => {
                void this.loadProposedTasks();
            });
    }

    showSectionStatus(id, message, type = "info") {
        const element = document.getElementById(id);
        element.textContent = message;
        element.classList.remove("error", "success");
        if (type !== "info") element.classList.add(type);
    }

    async loadMaterials(kind) {
        const plural = `${kind}s`;
        const container = document.getElementById(`${plural}-list`);
        const requestId = ++this.materialRequests[kind];
        try {
            const data = await this.request(`/api/materials?kind=${kind}`);
            if (requestId !== this.materialRequests[kind]) return;
            container.replaceChildren();
            const materials = data.materials || [];
            if (!materials.length) {
                container.appendChild(this.createElement("div", "empty-state",
                    kind === "document" ? "Нет документов" : "Нет совещаний"));
            }
            for (const material of materials) {
                const card = this.createElement("article", "material-card");
                card.appendChild(this.createElement("h3", "material-title", material.title));
                const details = [material.filename || "Создано в приложении"];
                if (material.created_at) {
                    details.push(new Date(material.created_at).toLocaleString("ru-RU"));
                }
                card.appendChild(this.createElement("div", "material-meta", details.join(" · ")));
                const actions = this.createElement("div", "material-actions");
                const open = this.createElement("button", "secondary-button", "Открыть");
                open.type = "button";
                open.addEventListener("click", () => void this.openMaterial(kind, material.id));
                const extract = this.createElement("button", "primary-button", "Найти поручения");
                extract.type = "button";
                extract.addEventListener("click", () => void this.extractTasks(kind, material.id));
                actions.append(open, extract);
                card.appendChild(actions);
                container.appendChild(card);
            }
            this.updateControls();
            return true;
        } catch (error) {
            if (requestId === this.materialRequests[kind]) {
                this.showSectionStatus(`${plural}-status`, error.message, "error");
            }
            return false;
        }
    }

    async uploadMaterial(kind) {
        if (this.isProcessing) return;
        const plural = `${kind}s`;
        const form = document.getElementById(`${kind}-upload-form`);
        const file = document.getElementById(`${kind}-file`).files[0];
        if (!file) return;
        const body = new FormData(form);
        body.set("kind", kind);
        const audio = /\.wav$/i.test(file.name);
        this.setProcessing(true, "materials");
        this.showSectionStatus(`${plural}-status`, audio
            ? "Загрузка и распознавание аудио..." : "Загрузка материала...");
        try {
            const data = await this.request("/api/materials/upload", "POST", body);
            form.reset();
            const loaded = await this.loadMaterials(kind);
            this.renderMaterial(kind, data.material);
            if (loaded) this.showSectionStatus(`${plural}-status`,
                "Материал сохранён. Нажмите «Найти поручения» для анализа.", "success");
            this.addNotification("Материал добавлен", data.material.title, "success");
        } catch (error) {
            this.showSectionStatus(`${plural}-status`, error.message, "error");
        } finally {
            this.setProcessing(false);
        }
    }

    renderMaterial(kind, material) {
        this.selectedMaterials[kind] = material.id;
        document.getElementById(`${kind}-preview-title`).textContent = material.title;
        document.getElementById(`${kind}-preview-content`).textContent = material.content;
        document.getElementById(`${kind}-preview`).hidden = false;
    }

    async openMaterial(kind, id) {
        if (this.isProcessing) return;
        this.setProcessing(true, "materials");
        try {
            const material = await this.request(`/api/materials/${encodeURIComponent(id)}`);
            this.renderMaterial(kind, material);
            this.showSectionStatus(`${kind}s-status`, "");
            const preview = document.getElementById(`${kind}-preview`);
            if (!preview.closest(".view").hidden) preview.scrollIntoView({block: "nearest"});
        } catch (error) {
            this.showSectionStatus(`${kind}s-status`, error.message, "error");
        } finally {
            this.setProcessing(false);
        }
    }

    async extractTasks(kind, id) {
        if (this.isProcessing) return;
        const statusId = `${kind}s-status`;
        this.setProcessing(true, "extraction");
        this.showSectionStatus(statusId, "AI анализирует материал...");
        try {
            const data = await this.request(
                `/api/proposed-tasks/extract/${encodeURIComponent(id)}`, "POST");
            const message = `Найдено поручений: ${data.extracted_count}. Новых сохранено: ${data.saved_count}.`;
            this.showSectionStatus(statusId, message, "success");
            this.addNotification("Анализ материала", message, "success");
            await this.loadProposedTasks();
            this.showView("proposed-tasks", false);
        } catch (error) {
            this.showSectionStatus(statusId, error.message, "error");
        } finally {
            this.setProcessing(false);
        }
    }

    // ==========================================
    // Предлагаемые задачи
    // ==========================================

    async loadProposedTasks() {
        const requestId = ++this.proposedRequestId;
        try {
            const data = await this.request("/api/proposed-tasks");
            if (requestId !== this.proposedRequestId) return false;
            this.proposedLoaded = true;
            this.renderProposedTasks(data.tasks || []);
            this.showSectionStatus("proposed-tasks-status", "");
            return true;
        } catch (error) {
            if (requestId === this.proposedRequestId) {
                this.showSectionStatus("proposed-tasks-status", error.message, "error");
            }
            return false;
        }
    }

    renderProposedTasks(tasks) {
        const container = document.getElementById("proposed-tasks-list");
        container.replaceChildren();
        if (!tasks.length) {
            container.appendChild(this.createElement("div", "empty-state", "Пока нет предлагаемых задач"));
        }
        for (const task of tasks) container.appendChild(this.createProposedTaskCard(task));
        this.updateProposedTasksCount();
        this.updateControls();
    }

    updateProposedTasksCount() {
        const list = document.getElementById("proposed-tasks-list");
        const pending = list.querySelectorAll(".proposed-task-card.pending").length;
        const created = list.querySelectorAll(".proposed-task-card.created").length;
        const rejected = list.querySelectorAll(".proposed-task-card.rejected").length;
        document.getElementById("proposed-tasks-count").textContent =
            `Ожидают подтверждения: ${pending} · Отправлено: ${created} · Отклонено: ${rejected}`;
    }

    createProposedTaskCard(task) {
        const card = this.createElement("article", `proposed-task-card priority-${task.priority}`);
        const pending = task.status === "pending";
        const created = task.status === "created";
        const rejected = task.status === "rejected";
        card.classList.add(pending ? "pending" : created ? "created" : rejected ? "rejected" : "unknown-status");
        card.appendChild(this.createElement("h3", "proposed-task-title", task.content));
        const sourceLabels = {document: "Документ", meeting: "Совещание", telegram: "Telegram"};
        const sourceLabel = sourceLabels[task.source_kind] || "Источник";
        const sourceTitle = String(task.source_title || "");
        const sourceText = task.source_kind === "telegram" && sourceTitle.startsWith("Telegram:")
            ? sourceTitle : `${sourceLabel}: ${sourceTitle}`;
        card.appendChild(this.createElement("div", "proposed-task-source", sourceText));
        if (!pending) {
            if (task.description) card.appendChild(this.createElement("div", "task-description", task.description));
            card.appendChild(this.createElement("div", "task-date",
                task.due_date ? `Срок: ${this.formatDate(task.due_date)}` : "Срок не установлен"));
            card.appendChild(this.createElement("span", `priority-badge priority-${task.priority}`,
                this.priorityLabels[task.priority]));
            card.appendChild(this.createElement("div",
                `proposed-task-status${created ? " created" : rejected ? " rejected" : ""}`,
                created ? "Отправлено в Todoist · сохранённая копия при отправке"
                    : rejected ? "Отклонена · не отправлена в Todoist" : "Неизвестный статус"));
            return card;
        }
        const form = this.createElement("form", "proposed-task-form");
        const title = this.createElement("input");
        title.type = "text";
        title.required = true;
        title.maxLength = 500;
        title.value = task.content;
        const description = this.createElement("textarea");
        description.rows = 3;
        description.maxLength = 4000;
        description.value = task.description || "";
        const date = this.createElement("input");
        date.type = "date";
        date.value = task.due_date || "";
        const priority = this.createElement("select");
        for (const value of [1, 2, 3, 4]) {
            const option = this.createElement("option", "", this.priorityLabels[value]);
            option.value = String(value);
            priority.appendChild(option);
        }
        priority.value = String(task.priority);
        const field = (labelText, control) => {
            const wrapper = this.createElement("div", "proposed-task-field");
            const label = this.createElement("label", "", labelText);
            control.id = `proposed-${task.id}-${control === title ? "title" : control === description ? "description" : control === date ? "date" : "priority"}`;
            label.htmlFor = control.id;
            wrapper.append(label, control);
            return wrapper;
        };
        const fields = this.createElement("div", "proposed-task-fields");
        fields.append(field("Срок (необязательно)", date), field("Приоритет", priority));
        form.append(field("Название", title), field("Описание", description), fields);
        const status = this.createElement("div", "proposed-task-status", "Ожидает подтверждения");
        status.setAttribute("role", "status");
        const actions = this.createElement("div", "proposed-task-actions");
        const save = this.createElement("button", "secondary-button", "Сохранить изменения");
        save.type = "submit";
        const send = this.createElement("button", "primary-button", "Создать в Todoist");
        send.type = "button";
        actions.append(save, send);
        form.append(actions, status);
        card.appendChild(form);
        const submit = async create => {
            if (this.isProcessing || !form.reportValidity()) return;
            const content = title.value.trim();
            if (!content) {
                status.textContent = "Введите название задачи";
                status.classList.add("error");
                return;
            }
            const data = {content, description: description.value.trim(),
                due_date: date.value || null, priority: Number(priority.value)};
            status.classList.remove("error", "success");
            status.textContent = create ? "Отправка в Todoist..." : "Сохранение...";
            this.setProcessing(true, "proposed");
            try {
                const url = `/api/proposed-tasks/${encodeURIComponent(task.id)}`;
                // Сохраняем актуальные значения формы перед отправкой.
                const edited = await this.request(url, "PUT", data);
                task = edited.task;
                card.querySelector(".proposed-task-title").textContent = task.content;
                for (const p of [1, 2, 3, 4]) card.classList.remove(`priority-${p}`);
                card.classList.add(`priority-${task.priority}`);
                if (create) {
                    const result = await this.request(`${url}/create`, "POST");
                    this.addNotification("Задача отправлена в Todoist", result.task.content, "success");
                    // Обновляем только эту карточку: другие формы могут содержать несохранённые изменения.
                    card.replaceWith(this.createProposedTaskCard(result.task));
                    this.updateProposedTasksCount();
                    await this.loadTasks();
                } else {
                    status.textContent = "Изменения сохранены";
                    status.classList.add("success");
                }
            } catch (error) {
                status.textContent = error.message;
                status.classList.add("error");
                if (create) await this.loadTasks();
            } finally {
                this.setProcessing(false);
            }
        };
        form.addEventListener("submit", event => {
            event.preventDefault();
            void submit(false);
        });
        send.addEventListener("click", () => void submit(true));
        return card;
    }

    // ==========================================
    // Telegram: группы и переписка
    // ==========================================

    bindTelegramEvents() {
        this.elements.telegramRefresh.addEventListener("click", () => {
            void this.loadTelegram();
        });
        this.elements.telegramGroup.addEventListener("change", () => {
            this.telegramSnapshot = null;
            document.getElementById("telegram-messages").replaceChildren();
            document.getElementById("telegram-messages-count").textContent = "";
            this.updateControls();
            void this.loadTelegram();
        });
        this.elements.telegramChat.addEventListener("click", () => {
            if (this.isProcessing) return;
            const group = this.telegramGroups.find(item =>
                String(item.chat_id) === this.elements.telegramGroup.value);
            if (!group) return;
            this.showView("tasks");
            if (!this.elements.messageInput.value.trim()) {
                this.elements.messageInput.value =
                    `Отправь в группу Telegram «${group.chat_title}» (chat_id: ${group.chat_id}) сообщение: `;
            }
            this.elements.messageInput.focus();
        });
    }

    async loadTelegram() {
        const requestId = ++this.telegramRequestId;
        this.telegramLoading = true;
        const select = this.elements.telegramGroup;
        const info = document.getElementById("telegram-group-info");
        const count = document.getElementById("telegram-messages-count");
        const container = document.getElementById("telegram-messages");
        const isCurrent = () => requestId === this.telegramRequestId && this.activeView === "telegram";
        try {
            const data = await this.request("/api/telegram/groups");
            if (!isCurrent()) return;
            const groups = data.groups || [];
            const previous = select.value;
            const group = groups.find(item => String(item.chat_id) === previous) || groups[0];
            const selected = group ? String(group.chat_id) : "";
            const optionsChanged = JSON.stringify(this.telegramGroups.map(item => [item.chat_id, item.chat_title])) !==
                JSON.stringify(groups.map(item => [item.chat_id, item.chat_title]));
            if (optionsChanged || !select.options.length || (!groups.length && select.options[0].value)) {
                select.replaceChildren();
                if (!groups.length) {
                    const option = this.createElement("option", "", "Нет сохранённых групп");
                    option.value = "";
                    select.appendChild(option);
                }
                for (const item of groups) {
                    const option = this.createElement("option", "", item.chat_title);
                    option.value = String(item.chat_id);
                    select.appendChild(option);
                }
            }
            this.telegramGroups = groups;
            select.value = selected;
            select.disabled = !groups.length;
            this.updateControls();
            if (!group) {
                info.textContent = "";
                count.textContent = "";
                this.telegramSnapshot = null;
                container.replaceChildren(this.createElement("div", "empty-state",
                    "Пока нет сохранённых сообщений групп Telegram"));
                this.showSectionStatus("telegram-status", "");
                return;
            }
            info.textContent = `Сохранено сообщений: ${group.message_count}`;
            if (previous !== selected) {
                this.telegramSnapshot = null;
                count.textContent = "";
                container.replaceChildren();
            }
            const result = await this.request(`/api/telegram/groups/${encodeURIComponent(selected)}/messages?limit=50`);
            if (!isCurrent() || select.value !== selected) return;
            const messages = result.messages || [];
            const botId = result.bot_id == null ? null : String(result.bot_id);
            const snapshot = JSON.stringify([selected, botId, messages]);
            if (snapshot !== this.telegramSnapshot) {
                const previousScroll = container.scrollTop;
                const followLatest = this.telegramSnapshot === null ||
                    container.scrollHeight - container.clientHeight - previousScroll <= 48;
                container.replaceChildren();
                for (const message of messages) {
                    const card = this.createElement("article", "material-card telegram-message");
                    if (botId !== null && String(message.user_id) === botId) {
                        card.classList.add("telegram-bot");
                    }
                    card.appendChild(this.createElement("h3", "material-title", message.user_name || "Неизвестный автор"));
                    const sent = new Date(message.sent_at);
                    card.appendChild(this.createElement("div", "material-meta",
                        Number.isNaN(sent.getTime()) ? String(message.sent_at || "") : sent.toLocaleString("ru-RU")));
                    const text = this.createElement("div", "task-description", message.text || "");
                    text.style.whiteSpace = "pre-wrap";
                    text.style.overflowWrap = "anywhere";
                    card.appendChild(text);
                    container.appendChild(card);
                }
                if (!messages.length) container.appendChild(this.createElement("div", "empty-state", "Нет сообщений"));
                this.telegramSnapshot = snapshot;
                container.scrollTop = followLatest ? container.scrollHeight : previousScroll;
            }
            count.textContent = `Показано последних сообщений: ${messages.length} из ${group.message_count}`;
            this.showSectionStatus("telegram-status", "");
        } catch (error) {
            if (isCurrent()) this.showSectionStatus("telegram-status", error.message, "error");
        } finally {
            if (isCurrent()) this.telegramLoading = false;
        }
    }

    // ==========================================
    // Вспомогательные методы
    // ==========================================

    createElement(tag, className = "", text = null) {

        const element =
            document.createElement(tag);

        if (className) {
            element.className = className;
        }

        if (text !== null) {
            element.textContent = text;
        }

        return element;
    }
}


document.addEventListener("DOMContentLoaded", () => {

    const app = new TodoistApp();

    app.init().catch(error => {

        console.error(
            "Ошибка запуска приложения:",
            error
        );
    });
});
