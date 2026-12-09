/* The classic edit picker fills the existing input; the normal Save persists it. */
$(document).ready(function () {
  var activeColumnId = null;
  var entries = [];
  var isHierarchical = false;
  var multiple = false;
  var selected = new Set();
  var pending = null;
  var generation = 0;
  var ready = false;
  var $modal = $('#ccValueModal');
  var editForm = document.getElementById('book_edit_frm');

  // Textareas submit LF, but stored values may still contain CRLF. Canonicalize
  // line endings for comparison and display only: the backend restores the
  // original stored spelling when the submitted text matches it.
  function normalizeLineEndings(value) {
    return String(value == null ? '' : value).replace(/\r\n?/g, '\n');
  }

  // One entry per logical category. The first spelling wins, so its hierarchy
  // depth and the server's stable order are retained.
  function dedupeEntries(list) {
    var seen = new Set();
    return list.filter(function (entry) {
      if (!entry.value || seen.has(entry.value)) return false;
      seen.add(entry.value);
      return true;
    });
  }

  if (editForm) {
    editForm.addEventListener('formdata', function (event) {
      // Native submission normalizes textarea line endings. Omit untouched
      // custom fields so a title-only edit cannot rewrite their saved values.
      editForm.querySelectorAll('[data-custom-column-text]').forEach(function (field) {
        if (field.value === field.defaultValue) {
          event.formData.delete(field.name);
        }
      });
    });
  }

  function renderList() {
    if (!ready) return;
    var filter = ($('#ccValueSearch').val() || '').toLowerCase();
    var $container = $('#ccValueList').empty();
    var shown = 0;
    entries.forEach(function (entry) {
      var value = entry.value;
      if (!value || (filter && value.toLowerCase().indexOf(filter) === -1)) return;
      shown += 1;
      // Values are text and DOM properties, never interpolated HTML attributes.
      var $input = $('<input>', { type: 'checkbox', class: 'cc-value-checkbox' })
        .val(value).prop('checked', selected.has(value));
      $('<div class="checkbox"></div>')
        .css('padding-left', (isHierarchical ? entry.depth * 20 : 0) + 'px')
        .append($('<label>').append($input).append(document.createTextNode(' ' + value)))
        .appendTo($container);
    });
    $('#ccValueEmpty').prop('hidden', shown !== 0 || !!filter);
    if (!shown && filter) {
      $container.append($('<div class="text-muted">').text($modal.data('no-match')));
    }
  }

  function readInputIntoSelection() {
    var value = $('#custom_column_' + activeColumnId).val() || '';
    // Commas are the multi-value delimiter; newlines belong to the value.
    selected = new Set((multiple ? value.split(',') : [value])
      .map(function (part) { return normalizeLineEndings(part).trim(); }).filter(Boolean));
  }

  function loadValues() {
    var currentGeneration = ++generation;
    if (pending) pending.abort();
    ready = false;
    entries = [];
    $('#ccValueApplyBtn, #ccValueAddBtn').prop('disabled', true);
    $('#ccValueEmpty, #ccValueInvalid').prop('hidden', true);
    $('#ccValueList').text($modal.data('loading'));
    pending = $.getJSON(getPath() + '/ajax/get_cc_tree/' + activeColumnId, function (data) {
      if (currentGeneration !== generation) return;
      isHierarchical = !!data.hierarchical;
      multiple = !!data.is_multiple;
      readInputIntoSelection();
      entries = dedupeEntries((data.entries || []).map(function (entry) {
        return { value: normalizeLineEndings(entry.value), depth: entry.depth || 0 };
      }));
      selected.forEach(function (value) {
        if (!entries.some(function (entry) { return entry.value === value; })) {
          entries.push({ value: value, depth: 0 });
        }
      });
      ready = true;
      $('#ccValueApplyBtn, #ccValueAddBtn').prop('disabled', false);
      renderList();
    }).fail(function (_, status) {
      if (currentGeneration !== generation || status === 'abort') return;
      $('#ccValueList').empty().append($('<div class="alert alert-danger">')
        .text($modal.data('load-error'))).append($('<button>', { type: 'button', class: 'btn btn-default' })
        .text($modal.data('retry')).on('click', loadValues));
    });
  }

  $('.btn-cc-picker').on('click', function () {
    activeColumnId = $(this).data('column-id');
    $('#ccValueModalTitle').text($(this).data('column-name'));
    $('#ccValueNew, #ccValueSearch').val('');
    $modal.modal('show');
    loadValues();
  });

  $modal.on('hidden.bs.modal', function () {
    generation += 1;
    if (pending) pending.abort();
  });
  $('#ccValueSearch').on('input', renderList);
  // Update the selection before filtering or adding can rebuild the DOM.
  $('#ccValueList').on('change', '.cc-value-checkbox', function () {
    if (this.checked) {
      if (!multiple) selected.clear();
      selected.add(this.value);
    } else selected.delete(this.value);
    renderList();
  });

  $('#ccValueAddBtn').on('click', function () {
    if (!ready) return;
    var raw = normalizeLineEndings($('#ccValueNew').val()).trim();
    if (multiple && raw.indexOf(',') !== -1) {
      $('#ccValueInvalid').prop('hidden', false);
      return;
    }
    var value = isHierarchical ? raw.split('.').map(function (s) { return s.trim(); })
      .filter(Boolean).join('.') : raw;
    if (!value) return;
    if (!entries.some(function (entry) { return entry.value === value; })) {
      entries.push({ value: value, depth: isHierarchical ? value.split('.').length - 1 : 0 });
    }
    if (!multiple) selected.clear();
    selected.add(value);
    $('#ccValueNew, #ccValueSearch').val('');
    $('#ccValueInvalid').prop('hidden', true);
    renderList();
  });
  $('#ccValueNew').on('keydown', function (event) {
    if (event.key === 'Enter') {
      event.preventDefault();
      $('#ccValueAddBtn').trigger('click');
    }
  });
  $('#ccValueApplyBtn').on('click', function () {
    if (!ready) return;
    $('#custom_column_' + activeColumnId).val(Array.from(selected).join(',\n')).trigger('input').trigger('change');
    $modal.modal('hide');
  });
});
