/* Independent frontend module: workshop_author_manage (update/delete own routes). */
(() => {
  window.XingtuWorkshopAuthorModule = {
    mount({ boot, rules, state, errorDisplayText = value => value, onPreview, onToast, onBackToAll }) {
      if (boot?.workshop_access !== "share" || !boot?.feature_modules?.workshop_author_manage) return null;
      const pane = document.getElementById("workshopPane");
      const searchRow = pane?.querySelector(".ws-search-row");
      const resultsBox = pane?.querySelector(".ws-results");
      if (!pane || !searchRow || !resultsBox || document.getElementById("wsScopeTabs")) return null;

      let mode = "all";
      let loading = false;
      let items = [];
      let editingId = null;
      let confirmDeleteId = null;

      const scopeBar = document.createElement("div");
      scopeBar.id = "wsScopeTabs";
      scopeBar.className = "ws-scope-tabs";
      scopeBar.setAttribute("role", "tablist");
      scopeBar.innerHTML = `
        <button type="button" class="ws-scope-btn active" data-scope="all" role="tab" aria-selected="true">전체 경로</button>
        <button type="button" class="ws-scope-btn" data-scope="mine" role="tab" aria-selected="false">내가 올린 경로</button>
      `;

      const mineBox = document.createElement("div");
      mineBox.id = "wsMineBox";
      mineBox.className = "ws-mine-box";
      mineBox.hidden = true;
      mineBox.innerHTML = `
        <div class="ws-mine-head">
          <span id="wsMineStatus">이 PC에서 올린 경로를 관리할 수 있습니다(이전 버전에서 올린 경로 포함)</span>
          <button type="button" class="text-btn" id="wsMineRefresh">새로고침</button>
        </div>
        <div id="wsMineList" class="ws-mine-list"></div>
      `;

      const topHead = pane.querySelector(".ws-top-head");
      if (topHead) {
        const staticTitle = document.getElementById("wsTopStaticTitle");
        if (staticTitle) staticTitle.hidden = true;
        topHead.insertBefore(scopeBar, topHead.firstChild);
      } else {
        pane.insertBefore(scopeBar, searchRow);
      }
      resultsBox.insertAdjacentElement("afterend", mineBox);

      const allFilterEls = [searchRow, document.getElementById("wsAreas"), document.getElementById("wsTags"), resultsBox];

      const setScope = (nextScope) => {
        mode = nextScope;
        for (const btn of scopeBar.querySelectorAll(".ws-scope-btn")) {
          const active = btn.dataset.scope === mode;
          btn.classList.toggle("active", active);
          btn.setAttribute("aria-selected", String(active));
        }
        const isMine = mode === "mine";
        for (const el of allFilterEls) {
          if (el) el.hidden = isMine;
        }
        mineBox.hidden = !isMine;
        if (isMine) loadMine();
        else if (typeof onBackToAll === "function") onBackToAll();
      };

      const renderMine = () => {
        const list = document.getElementById("wsMineList");
        const status = document.getElementById("wsMineStatus");
        if (!list) return;
        list.replaceChildren();
        if (loading) {
          status.textContent = "이 PC의 업로드 기록을 불러오는 중…";
          return;
        }
        status.textContent = items.length ? `이 PC에서 올린 경로 ${items.length}개` : "이 PC에서 올린 경로가 없습니다(또는 모두 삭제했습니다)";
        for (const row of items) {
          const card = document.createElement("div");
          card.className = "ws-card ws-mine-card";
          const head = document.createElement("div");
          head.className = "ws-card-head";
          const title = document.createElement("strong");
          title.textContent = row.title;
          const meta = document.createElement("span");
          meta.className = "ws-card-meta";
          const area = state.areaMap[row.area_id];
          const areaName = area && area.name === row.area_name ? (area.name_ko || area.name) : row.area_name;
          meta.textContent = `${areaName} · 경유 지점 ${row.stop_count}개 · 불러오기 ${row.downloads}회`;
          head.append(title, meta);

          const desc = document.createElement("p");
          desc.className = "ws-card-summary";
          desc.textContent = row.summary || "설명 없음";

          const actions = document.createElement("div");
          actions.className = "ws-mine-actions";

          const btnPrev = document.createElement("button");
          btnPrev.type = "button";
          btnPrev.className = "ws-secondary";
          btnPrev.textContent = "미리보기";
          btnPrev.onclick = () => onPreview && onPreview(row.id);

          const btnEdit = document.createElement("button");
          btnEdit.type = "button";
          btnEdit.className = "ws-secondary";
          btnEdit.textContent = editingId === row.id ? "편집 취소" : "편집하기";
          btnEdit.onclick = () => {
            editingId = editingId === row.id ? null : row.id;
            confirmDeleteId = null;
            renderMine();
          };

          const btnDel = document.createElement("button");
          btnDel.type = "button";
          btnDel.className = confirmDeleteId === row.id ? "ws-danger confirm" : "ws-danger";
          btnDel.textContent = confirmDeleteId === row.id ? "삭제 확인" : "삭제";
          btnDel.onclick = async () => {
            if (confirmDeleteId !== row.id) {
              confirmDeleteId = row.id;
              renderMine();
              return;
            }
            btnDel.disabled = true;
            try {
              const resp = await window.StarAtlasLocalFetch(`/api/workshop/routes/${encodeURIComponent(row.id)}`, { method: "DELETE" });
              const data = await resp.json();
              if (!resp.ok || !data.ok) throw new Error(errorDisplayText(data.error_ko || data.error) || "삭제 실패");
              items = items.filter((it) => it.id !== row.id);
              confirmDeleteId = null;
              if (editingId === row.id) editingId = null;
              onToast && onToast({ title: "창작마당에서 경로를 삭제했습니다", detail: row.title });
              renderMine();
            } catch (err) {
              onToast && onToast({ title: "삭제 실패", detail: err.message || "인터넷 연결을 확인하세요" });
              btnDel.disabled = false;
            }
          };

          actions.append(btnPrev, btnEdit, btnDel);
          card.append(head, desc, actions);

          if (editingId === row.id) {
            const form = document.createElement("form");
            form.className = "ws-mine-edit";
            const availableTags = (rules && rules.tags) || ["每日宝箱", "闪光奇波", "扫图", "采集"];
            const activeTags = new Set(row.tags || []);
            form.innerHTML = `
              <input name="title" maxlength="30" placeholder="경로 제목 (2~30자)" value="${row.title.replace(/"/g, "&quot;")}" required />
              <input name="author" maxlength="16" placeholder="작성자 닉네임 (1~16자)" value="${row.author.replace(/"/g, "&quot;")}" required />
              <textarea name="summary" maxlength="100" rows="2" placeholder="간단한 설명">${row.summary || ""}</textarea>
              <div class="ws-chips ws-edit-tags"></div>
              <label class="ws-replace-check"><input type="checkbox" name="replace_stops" /> 현재 직접 그린 경로의 경유 지점으로도 교체</label>
              <div class="ws-mine-edit-foot">
                <span class="ws-edit-err"></span>
                <button type="submit" class="ws-primary">변경 사항 저장</button>
              </div>
            `;
            const tagWrap = form.querySelector(".ws-edit-tags");
            for (const tag of availableTags) {
              const tb = document.createElement("button");
              tb.type = "button";
              tb.className = activeTags.has(tag) ? "ws-chip active" : "ws-chip";
              tb.textContent = ({"每日宝箱":"일일 보물상자","闪光奇波":"반짝 키보","扫图":"지도 탐색","采集":"채집"})[tag] || tag;
              tb.onclick = () => {
                if (activeTags.has(tag)) activeTags.delete(tag);
                else activeTags.add(tag);
                tb.classList.toggle("active", activeTags.has(tag));
              };
              tagWrap.appendChild(tb);
            }
            form.onsubmit = async (ev) => {
              ev.preventDefault();
              const errEl = form.querySelector(".ws-edit-err");
              const saveBtn = form.querySelector("button[type=submit]");
              errEl.textContent = "";
              saveBtn.disabled = true;
              try {
                const payload = {
                  title: form.title.value.trim(),
                  author: form.author.value.trim(),
                  summary: form.summary.value.trim(),
                  tags: [...activeTags],
                  replace_stops: Boolean(form.replace_stops.checked),
                };
                const rev = state.profileRevision != null ? `?profile_revision=${state.profileRevision}` : "";
                const resp = await window.StarAtlasLocalFetch(`/api/workshop/routes/${encodeURIComponent(row.id)}${rev}`, {
                  method: "PUT",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify(payload),
                });
                const data = await resp.json();
                if (!resp.ok || !data.ok) throw new Error(errorDisplayText(data.error_ko || data.error) || "수정 실패");
                items = items.map((it) => (it.id === row.id ? { ...it, ...data.route } : it));
                editingId = null;
                onToast && onToast({ title: "창작마당 경로를 수정했습니다", detail: data.route.title });
                renderMine();
              } catch (err) {
                errEl.textContent = err.message || "수정 실패";
                saveBtn.disabled = false;
              }
            };
            card.appendChild(form);
          }

          list.appendChild(card);
        }
      };

      const loadMine = async () => {
        loading = true;
        renderMine();
        try {
          const resp = await window.StarAtlasLocalFetch("/api/workshop/mine", { cache: "no-store" });
          const data = await resp.json();
          if (!resp.ok || !data.ok) throw new Error(errorDisplayText(data.error_ko || data.error) || "불러오기 실패");
          items = data.items || [];
        } catch (err) {
          items = [];
          const st = document.getElementById("wsMineStatus");
          if (st) st.textContent = err.message || "현재 창작마당에 연결할 수 없습니다";
          loading = false;
          return;
        }
        loading = false;
        renderMine();
      };

      for (const btn of scopeBar.querySelectorAll(".ws-scope-btn")) {
        btn.onclick = () => setScope(btn.dataset.scope);
      }
      document.getElementById("wsMineRefresh").onclick = loadMine;

      return {
        isMineActive: () => mode === "mine",
        refreshIfMine: () => { if (mode === "mine") loadMine(); },
      };
    },
  };
})();
