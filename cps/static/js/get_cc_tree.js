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

  var initialValues = new WeakMap();
  var pickerSelections = new WeakMap();

  function normalizeLineEndings(value) {
    return value.replace(/\r\n?/g, '\n');
  }

  function visibleSelection(field, values) {
    var text = normalizeLineEndings(values.join(multiple ? ',\n' : ''));
    return field.tagName === 'INPUT' ? text.replace(/\n/g, ' ') : text;
  }

  function categoryTokens(text) {
    return text.split(/(,\n?)/);
  }

  function reconcileSelection(text, previous, isMultiple) {
    if (text === previous.text) return previous.values;
    if (!isMultiple) return text.trim() ? [text.trim()] : [];
    if (previous.text && text.startsWith(previous.text + ',')) {
      var appended = text.slice(previous.text.length + 1).split(',');
      return previous.values.concat(appended.map(function (value) { return value.trim(); }).filter(Boolean));
    }

    // Keep separator tokens for matching. A comma inside a saved value must
    // not consume two other choices separated by the editor's comma and newline.
    var choicesByText = new Map();
    previous.values.forEach(function (value) {
      var displayed = normalizeLineEndings(value);
      var tokens = categoryTokens(displayed);
      var key = JSON.stringify(tokens);
      if (!choicesByText.has(key)) {
        choicesByText.set(key, { displayed: displayed, tokens: tokens, values: [], hits: 0 });
      }
      choicesByText.get(key).values.push(value);
    });
    // Some older categories contain commas. Try those before shorter choices.
    var choices = Array.from(choicesByText.values()).sort(function (a, b) {
      return b.tokens.length - a.tokens.length;
    });
    var tokens = categoryTokens(text);
    var matches = [];
    for (var index = 0; index < tokens.length;) {
      var choice = choices.find(function (candidate) {
        return candidate.hits < candidate.values.length && candidate.tokens.every(function (part, offset) {
          return part === tokens[index + offset];
        });
      });
      if (choice) {
        matches.push({ choice: choice, occurrence: choice.hits++ });
        index += choice.tokens.length + 1;
      } else {
        matches.push({ literal: tokens[index].trim() });
        index += 2;
      }
    }
    return matches.map(function (entry) {
      if (!entry.choice) return entry.literal;
      var choice = entry.choice;
      if (choice.values.length === 1) return choice.values[0];
      if (choice.hits === choice.values.length) return choice.values[entry.occurrence];
      // If an edit removed one of two identical-looking choices, the textarea
      // cannot tell us which one. Use the visible spelling for that value.
      return choice.displayed.trim();
    }).filter(Boolean);
  }

  function fieldSelection(field) {
    var previous = pickerSelections.get(field) || initialValues.get(field);
    return reconcileSelection(field.value, previous, multiple);
  }

  if (editForm) {
    editForm.querySelectorAll('[data-custom-column-text]').forEach(function (field) {
      initialValues.set(field, { text: field.value, values: JSON.parse(field.dataset.ccValues || '[]') });
    });
    editForm.addEventListener('formdata', function (event) {
      editForm.querySelectorAll('[data-custom-column-text]').forEach(function (field) {
        var initial = initialValues.get(field);
        var picked = pickerSelections.get(field);
        if (picked) {
          // Multipart normalizes line endings. JSON also preserves the boundaries
          // of older categories that contain a comma.
          var values = reconcileSelection(field.value, picked, picked.multiple);
          event.formData.set(field.name + '_picker', JSON.stringify(values));
        } else if (field.value === initial.text) {
          event.formData.delete(field.name);
        }
      });
    });
  }

  function collapsedLabel(value) {
    return value.replace(/[\t\n\f\r ]+/g, ' ').trim();
  }

  function appendDistinctLabel($label, value) {
    // A badge distinguishes an actual line ending from literal bracketed text.
    var markers = new Map([['\r\n', '[CRLF]'], ['\r', '[CR]'], ['\n', '[LF]'], ['\t', '[Tab]'], ['\f', '[FF]']]);
    value.split(/(\r\n|\r|\n|\t|\f|^[ ]+|[ ]+$| {2,})/).filter(Boolean).forEach(function (part) {
      var marker = markers.get(part) || (/^ +$/.test(part) ? '␠'.repeat(part.length) : null);
      if (marker) {
        $label.append(' ').append($('<span>', { class: 'label label-default' }).text(marker)).append(' ');
      } else {
        $label.append(document.createTextNode(part));
      }
    });
  }

  function renderList() {
    if (!ready) return;
    var filter = ($('#ccValueSearch').val() || '').toLowerCase();
    var $container = $('#ccValueList').empty();
    var shown = 0;
    var variants = new Map();
    entries.forEach(function (entry) {
      var label = collapsedLabel(entry.value);
      variants.set(label, (variants.get(label) || 0) + 1);
    });
    entries.forEach(function (entry) {
      var value = entry.value;
      var label = collapsedLabel(value);
      if (!label || (filter && label.toLowerCase().indexOf(filter) === -1)) return;
      var $label = $('<label>');
      var $input = $('<input>', { type: 'checkbox', class: 'cc-value-checkbox' })
        .data('categoryValue', value).prop('checked', selected.has(value));
      $label.append($input).append(' ');
      if (variants.get(label) > 1) {
        appendDistinctLabel($label, value);
      } else {
        $label.append(document.createTextNode(label));
      }
      shown += 1;
      $('<div class="checkbox"></div>')
        .css('padding-left', (isHierarchical ? entry.depth * 20 : 0) + 'px')
        .append($label)
        .appendTo($container);
    });
    $('#ccValueEmpty').prop('hidden', shown !== 0 || !!filter);
    if (!shown && filter) {
      $container.append($('<div class="text-muted">').text($modal.data('no-match')));
    }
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
      var field = document.getElementById('custom_column_' + activeColumnId);
      selected = new Set(fieldSelection(field));
      entries = data.entries || [];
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
    var value = $(this).data('categoryValue');
    if (this.checked) {
      if (!multiple) selected.clear();
      selected.add(value);
    } else selected.delete(value);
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
    var field = document.getElementById('custom_column_' + activeColumnId);
    var values = Array.from(selected);
    $(field).val(visibleSelection(field, values)).trigger('input').trigger('change');
    pickerSelections.set(field, { text: field.value, values: values, multiple: multiple });
    $modal.modal('hide');
  });
});
