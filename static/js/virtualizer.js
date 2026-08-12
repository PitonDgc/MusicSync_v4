// ===== VIRTUALIZED LIST =====
// Переиспользуемый виртуализатор для длинных списков фиксированной высоты.
// Контейнер (скроллер) получает два дочерних узла:
//   .vlist-spacer  — задаёт полную высоту списка (псевдо-скроллбар)
//   .vlist-viewport — абсолютно позиционированные строки (только видимые)
(function (global) {
  'use strict';

  function VirtualList(container, opts) {
    opts = opts || {};
    this.container = container;
    this.rowHeight = opts.rowHeight || 64;
    this.overscan = opts.overscan || 10;
    this.createRow = opts.createRow || null;
    this.renderRow = opts.renderRow || null;

    this.data = [];
    this._pool = [];
    this._rendered = new Map();
    this._raf = 0;
    this._measured = false;

    this.spacer = document.createElement('div');
    this.spacer.className = 'vlist-spacer';
    this.viewport = document.createElement('div');
    this.viewport.className = 'vlist-viewport';
    container.appendChild(this.spacer);
    container.appendChild(this.viewport);

    this._onScroll = this._onScroll.bind(this);
    this.container.addEventListener('scroll', this._onScroll, { passive: true });
  }

  VirtualList.prototype._onScroll = function () {
    if (this._raf) return;
    var self = this;
    this._raf = requestAnimationFrame(function () {
      self._raf = 0;
      self._update(false);
    });
  };

  VirtualList.prototype.setData = function (data) {
    this.data = data || [];
    var pool = this._pool;
    this._rendered.forEach(function (el) {
      el.remove();
      pool.push(el);
    });
    this._rendered.clear();
    this._setSpacer();
    this._update(false);
    this._scheduleUpdate();
  };

  VirtualList.prototype.appendData = function (more) {
    if (!more || !more.length) return;
    this.data = this.data.concat(more);
    this._setSpacer();
    this._update(false);
  };

  VirtualList.prototype.refresh = function () {
    this._update(true);
  };

  VirtualList.prototype._scheduleUpdate = function () {
    if (this._raf) return;
    var self = this;
    this._raf = requestAnimationFrame(function () {
      self._raf = 0;
      self._update(false);
    });
  };

  VirtualList.prototype._setSpacer = function () {
    this.spacer.style.height = (this.data.length * this.rowHeight) + 'px';
  };

  VirtualList.prototype._range = function () {
    var n = this.data.length;
    if (!n) return null;
    var st = this.container.scrollTop || 0;
    var vh = this.container.clientHeight || 0;
    var start = Math.max(0, Math.floor(st / this.rowHeight) - this.overscan);
    var end = Math.min(n, Math.ceil((st + vh) / this.rowHeight) + this.overscan);
    return { start: start, end: end };
  };

  VirtualList.prototype._update = function (force) {
    var range = this._range();
    if (!range) {
      this._clearAll();
      return;
    }
    var start = range.start, end = range.end;
    var rendered = this._rendered, pool = this._pool;

    rendered.forEach(function (el, idx) {
      if (idx < start || idx >= end) {
        el.remove();
        pool.push(el);
        rendered.delete(idx);
      }
    });

    for (var i = start; i < end; i++) {
      var el = rendered.get(i);
      if (el) {
        if (force && this.renderRow) this.renderRow(el, this.data[i], i);
        continue;
      }
      el = pool.pop() || (this.createRow ? this.createRow() : null);
      if (!el) continue;
      el.style.top = (i * this.rowHeight) + 'px';
      this.viewport.appendChild(el);
      rendered.set(i, el);
      if (this.renderRow) this.renderRow(el, this.data[i], i);

      if (!this._measured) {
        this._measured = true;
        var h = el.offsetHeight;
        if (h > 0 && Math.abs(h - this.rowHeight) > 1) {
          this.rowHeight = h;
          this._setSpacer();
          this._update(false);
          return;
        }
      }
    }
  };

  VirtualList.prototype._clearAll = function () {
    var pool = this._pool;
    this._rendered.forEach(function (el) {
      el.remove();
      pool.push(el);
    });
    this._rendered.clear();
    this.spacer.style.height = '0px';
  };

  VirtualList.prototype.destroy = function () {
    this.container.removeEventListener('scroll', this._onScroll);
    if (this._raf) cancelAnimationFrame(this._raf);
    this._clearAll();
    this.spacer.remove();
    this.viewport.remove();
  };

  global.VirtualList = VirtualList;
})(window);
