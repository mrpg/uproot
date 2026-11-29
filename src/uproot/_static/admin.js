/**
 * Admin dashboard utilities for rendering rooms, sessions, and configs.
 */

const ui = uproot.vars._uproot_internal;

// ============================================================================
// Date/Time Utilities
// ============================================================================

function epochToLocalDateTime(epochSeconds) {
    return new Date(epochSeconds * 1000).toLocaleString();
}

function epochToLocalISO(epochSeconds) {
    const d = new Date(epochSeconds * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return (
        String(d.getFullYear()).padStart(4, "0") + "-" +
        pad(d.getMonth() + 1) + "-" +
        pad(d.getDate()) + ", " +
        pad(d.getHours()) + ":" +
        pad(d.getMinutes()) + ":" +
        pad(d.getSeconds())
    );
}

// ============================================================================
// DOM Helper Functions
// ============================================================================

/**
 * Creates an element with the given tag, className, and optional attributes.
 */
function createElement(tag, className, attrs = {}) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    Object.entries(attrs).forEach(([key, value]) => {
        if (key === "textContent") {
            el.textContent = value;
        } else if (key === "innerHTML") {
            el.innerHTML = value; // SAFE - only used with sanitized content
        } else {
            el.setAttribute(key, value);
        }
    });
    return el;
}

function getPaginationLabel(name) {
    const [first = "", second = ""] = Array.from(name.trim());
    return first.toLocaleUpperCase() + second.toLocaleLowerCase();
}

/**
 * Creates a table row with label and value for d-table layout.
 */
function createTableRow(label, value, options = {}) {
    const {
        valueIsLink = false,
        linkHref = "",
        isMonospace = false,
        isNA = false
    } = options;

    const row = createElement("div", "d-table-row");

    const labelSpan = createElement("span",
        "d-table-cell fs-sm fw-medium opacity-75 pe-4 text-ls-uppercase text-nowrap text-uppercase",
        { textContent: label }
    );

    let valueClass = "d-table-cell w-100";
    if (isNA) valueClass += " text-body-tertiary";
    if (isMonospace) valueClass += " font-monospace"; else valueClass += " fvn-proportional-nums";

    const valueSpan = createElement("span", valueClass);

    if (valueIsLink && linkHref) {
        valueSpan.innerHTML = `<a class="link-subtle" href="${linkHref}">${encodeURIComponent(value)}</a>`; // SAFE
    } else {
        valueSpan.textContent = value;
    }

    row.appendChild(labelSpan);
    row.appendChild(valueSpan);
    return row;
}

/**
 * Creates a badge element.
 */
function createBadge(text, className) {
    return createElement("div", className, { textContent: text });
}

// ============================================================================
// Tabulator Header Filters
// ============================================================================

/**
 * Column options for a header filter with one optional operator prefix.
 * Contains searches use literal text; equality and ordering use numbers only
 * in numeric columns. `number` maps a cell value to its numeric part.
 * Documented at https://uproot.science/running/admin/#player-monitor
 */
function headerFilterColumn(numeric = false, number = value => value) {
    return {
        headerFilter: "input",
        headerFilterFunc: headerFilter,
        headerFilterFuncParams: { numeric, number },
    };
}

function headerFilter(headerValue, rowValue, rowData, { numeric, number }) {
    const input = String(headerValue ?? "");
    const operator = input.match(/^(?:!=|[<>]=?|[=!])/)?.[0] || "";
    const operand = input.slice(operator.length);
    if (!operand) return true;

    const text = String(rowValue ?? "").toLowerCase();
    const query = operand.toLowerCase();

    switch (operator) {
        case "": return text.includes(query);
        case "!": return !text.includes(query);
        case "=":
            if (!numeric) return text === query;
            break;
        case "!=":
            if (!numeric) return text !== query;
            break;
    }

    if (!numeric) return true;

    const target = filterNumber(operand);
    // Ignore unfinished or invalid comparisons while the user is typing.
    if (Number.isNaN(target)) return true;

    const value = filterNumber(rowValue == null ? rowValue : number(rowValue));
    if (Number.isNaN(value)) return operator === "!=";

    switch (operator) {
        case "=": return value === target;
        case "!=": return value !== target;
        case ">": return value > target;
        case ">=": return value >= target;
        case "<": return value < target;
        case "<=": return value <= target;
    }
}

/**
 * Parses decimal notation, including Python's "inf" and Decimal's "Infinity".
 */
function filterNumber(value) {
    if (typeof value === "number") return value;
    if (typeof value !== "string") return NaN;
    const text = value.trim();
    const sign = text.startsWith("-") ? -1 : 1;
    if (/^[+-]?inf(?:inity)?$/i.test(text)) return sign * Infinity;
    return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text) ? Number(text) : NaN;
}

/**
 * Header editors need literal punctuation, even when Tabulator maps it to a
 * table navigation shortcut (for example, "!" to Page Up).
 */
function allowHeaderFilterKeys(tableEl) {
    const header = tableEl.querySelector(".tabulator-header");
    for (const eventType of ["keydown", "keyup"]) {
        header.addEventListener(eventType, event => {
            if (event.target.closest(".tabulator-header-filter")) event.stopPropagation();
        });
    }
}

// ============================================================================
// URL Helpers
// ============================================================================

/**
 * Constructs an admin area URL for a given resource type and name.
 */
function adminUrl(type, name) {
    return `${uproot.vars.root}/admin/${type}/${encodeURIComponent(name)}/`;
}

/**
 * Constructs a URL for creating a new session with a given config.
 */
function newSessionUrl(config) {
    return `${uproot.vars.root}/admin/sessions/new/?config=${encodeURIComponent(config)}`;
}

// ============================================================================
// Room Rendering
// ============================================================================

function renderRooms(rooms, containerId) {
    const container = I(containerId);
    const sortedRooms = uproot.sort(Object.values(rooms), room => room.name);

    if (sortedRooms.length > 0) {
        container.innerHTML = ""; // SAFE
    }

    sortedRooms.forEach(room => {
        const col = createElement("div", "mb-4 uproot-pagination-item");
        col.dataset.paginationLabel = getPaginationLabel(room.name);
        const card = createElement("div", "border-uproot callout card");

        // Card header
        const cardHeader = createElement("div", "bg-white border-0 card-header pe-0");
        const headerContent = createElement("div",
            "align-items-center border-bottom border-uproot-light d-flex justify-content-between pb-2 text-uproot"
        );

        const title = createElement("h5", "fw-semibold mb-0 pb-1 me-3 overflow-x-auto text-nowrap");
        const roomUrl = adminUrl("room", room.name);
        title.innerHTML = `<a class="link-offset-2 link-underline-opacity-0 link-underline-opacity-100-hover link-underline-uproot text-uproot" href="${roomUrl}"><span class="font-monospace">${encodeURIComponent(room.name)}</span> &nbsp;<i class="font-bi" style="font-size-adjust: 0.6;">&#xF56B;</i></a>`; // SAFE

        const statusBadge = createBadge(
            room.open ? _("room is Open") : _("Closed"),
            room.open
                ? "badge bg-success border border-success my-1"
                : "badge border border-danger my-1 text-danger"
        );

        const rightCol = document.createElement("div");
        rightCol.appendChild(statusBadge);

        headerContent.appendChild(title);
        headerContent.appendChild(rightCol);
        cardHeader.appendChild(headerContent);
        card.appendChild(cardHeader);

        // Card body
        const cardBody = createElement("div",
            "bg-white card-body d-flex justify-content-between pb-1 pe-0 pt-1 rounded-bottom"
        );

        const leftCol = createElement("div", "overflow-x-auto me-3");
        const infoTable = createElement("div", "col d-table mb-2");

        // Session row
        if (room.sname) {
            const sessionUrl = adminUrl("session", room.sname);
            infoTable.appendChild(createTableRow(_("Session"), room.sname, {
                valueIsLink: true,
                linkHref: sessionUrl,
                isMonospace: true
            }));
        } else {
            infoTable.appendChild(createTableRow(_("Session"), _("N/A"), { isNA: true }));
        }

        // Config row
        infoTable.appendChild(createTableRow(
            _("Config"),
            room.config || _("N/A"),
            { isMonospace: !!room.config, isNA: !room.config }
        ));

        // Labels row (an empty list requires a label but accepts any)
        const anyLabel = room.labels != null && room.labels.length === 0;
        if (room.labels == null) {
            infoTable.appendChild(createTableRow(_("Labels"), _("N/A"), { isNA: true }));
        } else if (anyLabel) {
            infoTable.appendChild(createTableRow(_("Labels"), _("any")));
        } else {
            const labelsRow = createTableRow(_("Labels"), String(room.labels.length));
            labelsRow.title = room.labels.slice(0, 5).join(", ") + (room.labels.length > 5 ? "..." : "");
            infoTable.appendChild(labelsRow);
        }

        // Join mode row
        const freejoin = room.labels == null && room.capacity == null;
        infoTable.appendChild(createTableRow(_("Join mode"),
            anyLabel ? _("any label accepted") : freejoin ? _("free join") : _("restricted")));

        leftCol.appendChild(infoTable);
        cardBody.appendChild(leftCol);

        // Capacity badges
        const badges = createElement("div", "align-items-end d-flex flex-column justify-content-center");

        let nPlayers = 0;
        if (room.sname && uproot.vars.sessions[room.sname]) {
            nPlayers = uproot.vars.sessions[room.sname].n_players;
        }

        const fillBadgeClass = (fillRatio) =>
            fillRatio >= 1
                ? "badge bg-success border border-success mb-2"
                : fillRatio >= 0.9
                    ? "badge bg-warning border border-warning mb-2 text-dark"
                    : "badge bg-danger border border-danger mb-2";

        // Capacity badge (preset labels cap the room, as in server3.roommain)
        const capacity = room.capacity ?? (room.labels?.length || null);
        let capacityClass;
        if (capacity != null) {
            capacityClass = room.open
                ? fillBadgeClass(capacity ? nPlayers / capacity : 1)
                : "badge border border-danger mb-2 text-danger";
        } else {
            capacityClass = room.open
                ? "badge bg-success border border-success mb-2"
                : "badge border border-success mb-2 text-success";
        }
        badges.appendChild(createBadge(
            `${_("Capacity")}: ${capacity != null ? capacity : "∞"}`,
            capacityClass
        ));

        // Players badge
        if (room.sname && uproot.vars.sessions[room.sname]) {
            const playersClass = capacity != null
                ? fillBadgeClass(capacity ? nPlayers / capacity : 1)
                : "badge bg-success border border-success mb-2";
            badges.appendChild(createBadge(
                `${_("Players")}: ${nPlayers}`,
                playersClass
            ));
        }

        if (badges.children.length > 0) {
            cardBody.appendChild(badges);
        }

        if (cardBody.children.length > 0) {
            card.appendChild(cardBody);
        }

        col.appendChild(card);
        container.appendChild(col);
    });
}

// ============================================================================
// Session Rendering
// ============================================================================

function renderSessions(sessions, containerId) {
    const container = I(containerId);
    const sortedSessions = uproot.sort(Object.values(sessions), (a, b) => (b.created || 0) - (a.created || 0));

    if (sortedSessions.length > 0) {
        container.innerHTML = ""; // SAFE
    }

    sortedSessions.forEach(session => {
        const col = createElement("div", "mb-4 uproot-pagination-item");
        const card = createElement("div", "callout card border-uproot-light");

        // Card header
        const cardHeader = createElement("div", "bg-white border-0 card-header pe-0");
        const headerContent = createElement("div",
            "align-items-center border-bottom border-uproot-light d-flex justify-content-between pb-2"
        );

        if (session.sname) {
            const title = createElement("h5", "d-inline-block fw-semibold mb-1 me-3 overflow-x-auto text-nowrap");
            const sessionUrl = adminUrl("session", session.sname);
            title.innerHTML = `<a class="link-dark link-offset-2 link-underline-opacity-0 link-underline-opacity-100-hover" href="${sessionUrl}"><span class="font-monospace">${encodeURIComponent(session.sname)}</span> &nbsp;<i class="font-bi" style="font-size-adjust: 0.60;">&#xF56B;</i></a>`; // SAFE
            headerContent.appendChild(title);
        }

        if (session.created) {
            const time = createElement("small",
                "badge border border-opacity-0 border-white fw-normal px-0 my-1 text-body-tertiary",
                { textContent: `${_("Created")}: ${epochToLocalDateTime(session.created)}` }
            );
            headerContent.appendChild(time);
        }

        cardHeader.appendChild(headerContent);

        // Card body
        const cardBody = createElement("div",
            "bg-white card-body d-flex flex-row justify-content-between pb-1 pe-0 pt-0 rounded-bottom"
        );

        const infoTableWrapper = createElement("div", "overflow-x-auto me-3");
        const infoTable = createElement("div", "d-table mb-2 mt-1");

        // Room row
        if (session.room) {
            const roomUrl = adminUrl("room", session.room);
            infoTable.appendChild(createTableRow(_("Room"), session.room, {
                valueIsLink: true,
                linkHref: roomUrl,
                isMonospace: true
            }));
        } else {
            infoTable.appendChild(createTableRow(_("Room"), _("N/A"), { isNA: true }));
        }

        // Config row
        infoTable.appendChild(createTableRow(
            _("Config"),
            session.config || _("N/A"),
            { isMonospace: !!session.config, isNA: !session.config }
        ));

        // Description row
        infoTable.appendChild(createTableRow(
            _("Description"),
            session.description || _("N/A"),
            { isNA: !session.description }
        ));

        infoTableWrapper.appendChild(infoTable);
        cardBody.appendChild(infoTableWrapper);

        // Badges
        const badges = createElement("div", "align-items-end d-flex flex-column justify-content-center");

        if (session.n_players != null) {
            badges.appendChild(createBadge(
                `${_("Players")}: ${session.n_players}`,
                "badge bg-uproot border border-uproot mb-2"
            ));
        }

        if (session.n_groups != null) {
            badges.appendChild(createBadge(
                `${_("Groups")}: ${session.n_groups}`,
                "badge bg-white border border-uproot ms-2 text-uproot"
            ));
        }

        if (badges.children.length > 0) {
            cardBody.appendChild(badges);
        }

        card.appendChild(cardHeader);
        if (cardBody.children.length > 0) {
            card.appendChild(cardBody);
        }

        col.appendChild(card);
        container.appendChild(col);
    });
}

// ============================================================================
// Config/App Rendering
// ============================================================================

function renderConfigsApps(data, containerId) {
    const container = I(containerId);

    const select = createElement("select", "font-monospace form-select", {
        id: "configs-apps-select",
        name: "config"
    });

    select.addEventListener("change", (e) => {
        if (typeof configSelected !== "undefined") {
            configSelected(e.target.value);
        }
    });

    ["configs", "apps"].forEach(groupKey => {
        if (!data[groupKey]) return;

        const optgroup = createElement("optgroup", "", {
            label: groupKey.charAt(0).toUpperCase() + groupKey.slice(1)
        });

        Object.entries(data[groupKey]).forEach(([key, value]) => {
            if (key == null) return;

            const displayKey = key.startsWith("~") ? key.substring(1) : key;
            const option = createElement("option", "", { value: key });
            option.textContent = (value != null && value !== "")
                ? `${displayKey}: ${value}`
                : displayKey;

            optgroup.appendChild(option);
        });

        select.appendChild(optgroup);
    });

    container.appendChild(select);

    const label = createElement("label", "", { textContent: _("Config or app") });
    label.htmlFor = "configs-apps-select";
    container.appendChild(label);

    return select;
}

function renderConfigsAppsCards(data, containerId, groupKey) {
    const container = I(containerId);
    container.innerHTML = "";  // SAFE
    if (!data[groupKey]) return;

    const card = createElement("div", "mb-3");

    const cardBodyClass = groupKey === "configs"
        ? "bg-light border-uproot-subtle"
        : "bg-light border-uproot-subtle-light";

    const cardTitleFontClass = groupKey === "configs"
        ? ""
        : "font-monospace";

    const listGroup = createElement("div", "uproot-pagination");

    const entries = Object.entries(data[groupKey])
        .map(([key, value]) => ({
            key,
            value,
            displayKey: key.startsWith("~") ? key.substring(1) : key
        }))
        .sort((a, b) => a.displayKey.localeCompare(b.displayKey, undefined, { sensitivity: "base" }));

    entries.forEach(({ key, value, displayKey }) => {
        const item = createElement("div",
            "align-items-start border-start callout d-flex justify-content-between px-3 py-2 mb-3 uproot-pagination-item " +
            cardBodyClass
        );
        item.dataset.paginationLabel = getPaginationLabel(displayKey);

        const content = createElement("div", "flex-grow-1 overflow-x-auto");

        const title = createElement("div", cardTitleFontClass + " fw-semibold h5 my-2", {
            textContent: displayKey
        });
        content.appendChild(title);

        if (value != null && value !== "") {
            const desc = createElement("div", "d-table mb-2");
            const descLabel = createElement("div",
                "d-table-cell fs-sm fw-medium opacity-75 pe-4 text-ls-uppercase text-nowrap text-uppercase",
                { textContent: key.startsWith("~") ? _("Description") : _("Apps") }
            );
            const descContent = createElement("div",
                key.startsWith("~") ? "d-table-cell fvn-proportional-nums w-100" : "d-table-cell font-monospace w-100",
                { textContent: value }
            );
            desc.appendChild(descLabel);
            desc.appendChild(descContent);
            content.appendChild(desc);
        }

        item.appendChild(content);

        const detailsLink = createElement("a", "btn btn-sm btn-outline-uproot btn-launch flex-grow-0", {
            href: newSessionUrl(key),
            title: _("New session")
        });
        detailsLink.innerHTML = `<span class="font-bi">&#xF4FA;</span>`; // SAFE
        item.appendChild(detailsLink);

        listGroup.appendChild(item);
    });

    card.appendChild(listGroup);
    container.appendChild(card);
}

function praise() {
    uproot.invoke("praise").then((text) => {
        const el = document.createElement("p");
        el.textContent = text;
        uproot.alert(el.outerHTML);
    });
}

function dismissAnnouncements() {
    uproot.invoke("dismiss_announcements").then(() => {
        document.getElementById("nudge-announcements")?.remove();
    });
}

function announcements() {
    uproot.invoke("announcements").then((data) => {
        if (data.error) {
            uproot.alert(`<p>${_("We couldn't load announcements.")} ${_("Please visit")} <a class="link-uproot" href="https://uproot.science/" target="_blank">uproot.science</a>.</p>`);
            return;
        } else {
            document.getElementById("nudge-announcements")?.remove();
        }

        let safeHTML = `<p class="alert alert-uproot border-uproot callout text-black" role="alert">`;

        safeHTML += _("You are running version #i_am#. The current version is #recommended#.")
            .replace("#i_am#", uproot.escape(uproot.vars.uproot_version))
            .replace("#recommended#", uproot.escape(data.recommendedVersion));

        safeHTML += `<a class="link-uproot link-underline-opacity-0 ms-1" href="https://uproot.science/upgrade/" target="_blank" title="${_("How to upgrade")}" aria-label="${_("How to upgrade")}"><i class="bi bi-book"></i></a>`;

        safeHTML += "</p>";

        if (!data.versionIsCurrent) {
            safeHTML += `<p class="alert alert-danger border-danger callout text-black" role="alert">`;
            safeHTML += _("Your version is outdated.");
            safeHTML += "</p>";
        }
        else if (data.versionAnnouncement == null) {
            safeHTML += `<p class="alert alert-success border-success callout text-black" role="alert">`;
            safeHTML += _("Your version appears to be up to date.");
            safeHTML += "</p>";
        }

        // Announcement HTML is rendered server-side with raw HTML escaped.
        if (data.generalAnnouncement) {
            safeHTML += `<div class="alert alert-warning border-warning callout text-black" role="alert">
                             <b>${_("General announcement")}</b>:
                             ${data.generalAnnouncementHtml}
                         </div>`;
        }

        if (data.versionAnnouncement != null) {
            safeHTML += '<div class="alert alert-danger border-danger callout text-black" role="alert">';
            safeHTML += `<b>${_("Announcement for your version")}</b>: `;
            safeHTML += data.versionAnnouncementHtml;
            safeHTML += "</div>";
        }

        uproot.alert(safeHTML);
    });
}
