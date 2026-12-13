// Champ Agents webhook: receives new rows from the GitHub agents and adds them to the "Champ Agents - Leads" Sheet.
var SECRET = 'PASTE_SECRET_HERE';
var SHEET_ID = 'PASTE_SHEET_ID_HERE';
function doPost(e) {
  var d = JSON.parse(e.postData.contents);
  if (d.secret !== SECRET) return ContentService.createTextOutput('denied');
  var ss = SpreadsheetApp.openById(SHEET_ID);
  var sh = ss.getSheetByName(d.tab) || ss.insertSheet(d.tab);
  if (sh.getLastRow() === 0) sh.appendRow(d.fields);
  if (d.rows && d.rows.length) sh.getRange(sh.getLastRow() + 1, 1, d.rows.length, d.rows[0].length).setValues(d.rows);
  return ContentService.createTextOutput('ok ' + d.rows.length + ' rows -> ' + d.tab);
}
function test() { SpreadsheetApp.openById(SHEET_ID).getName(); }
