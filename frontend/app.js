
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
            saveSettings: document.querySelector(
                "#settings-form button[type='submit']"
            )
        };

        this.greeting = (
            "Здравствуйте! Я помогу вам создавать, " +
            "изменять, завершать и удалять задачи " +
            "в Todoist. Чем могу помочь?"
        );
    }

    async init() {

        this.bindEvents();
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

        const options = {
            method: method,
            cache: "no-store",
            headers: {
                "Content-Type": "application/json"
            }
        };

        if (body !== null) {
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

    showView(viewName) {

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

        this.elements.saveSettings.disabled =
            settingsDisabled;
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
                this.elements.todoistToken.value.trim()
        };

        this.setProcessing(true, "settings");

        this.showSettingsStatus(
            "Проверяем подключения к MCP и Todoist..."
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

            this.showSettingsStatus(
                data.message + "\n\n" +
                `MCP: подключён. Инструментов: ${
                    mcp.tools_count ?? "—"
                }.\n` +
                `Todoist: подключён. Активных задач: ${
                    todoist.active_tasks ?? "—"
                }.`,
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
