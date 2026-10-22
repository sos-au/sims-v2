// Demo data for the SIMS reports prototype. Shapes mirror apps/frontend/src/lib/reports-dashboard-api.ts
(function () {
  function mk(columns, rows, ms) {
    var num = columns.map(function (c, i) { return i; }).filter(function (i) {
      return rows.length && rows.every(function (r) { return r[i] !== null && r[i] !== "" && !isNaN(Number(r[i])); });
    });
    return { columns: columns, rows: rows, num: num, labelCol: 0, valueCol: 1, ms: ms, count: rows.length };
  }
  var S = [
    ["Harpreet Kaur", "MEL-0412", "F", "Langar", "0412 553 018", "ACTIVE", "2019-03-14", 41],
    ["Gurdeep Singh", "MEL-0137", "M", "Parking", "0433 120 774", "ACTIVE", "2014-06-02", 38],
    ["Kamaljit Dhillon", "MEL-0164", "F", "Langar", "0415 772 019", "ACTIVE", "2014-09-21", 37],
    ["Rajesh Verma", "MEL-0203", "M", "Security", "0418 334 905", "ACTIVE", "2015-11-08", 35],
    ["Manpreet Sandhu", "MEL-0349", "M", "Langar", "0422 908 115", "ACTIVE", "2017-05-27", 33],
    ["Arjun Mehta", "MEL-0517", "M", "Security", "0426 489 661", "ACTIVE", "2021-07-11", 31],
    ["Anita Sharma", "MEL-0588", "F", "First aid", "0401 876 223", "ACTIVE", "2022-02-19", 30],
    ["Priya Nair", "MEL-0655", "F", "Sound", "0439 261 507", "ACTIVE", "2024-01-07", 28],
    ["Jaspreet Bains", "MEL-0698", "M", "Parking", "0447 315 228", "ACTIVE", "2026-07-05", 14],
    ["Simran Gill", "MEL-0721", "F", "Shoe stall", "0450 117 642", "ACTIVE", "2026-08-16", 9],
    ["Neha Kapoor", "MEL-0733", "F", "Langar", "0468 230 954", "ACTIVE", "2026-09-13", 5],
    ["Vikram Malhotra", "MEL-0290", "M", "Parking", "0407 645 380", "INACTIVE", "2016-04-30", 0],
  ];
  var months = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"];
  var mv = [[182, 611], [175, 590], [190, 648], [201, 702], [188, 655], [179, 601], [196, 688], [204, 731], [211, 760], [143, 498]];

  var queries = [
    {
      id: "q-month", name: "Attendance by month — 2026",
      desc: "Distinct sevadars and total check-ins per month since January.",
      by: "Demo Admin", updated: "18/10/2026", rel: "4 days ago",
      sql: "SELECT strftime('%Y-%m', att.attended_on) AS month,\n       COUNT(DISTINCT att.sevadar_id)     AS sevadars,\n       COUNT(*)                           AS check_ins\nFROM attendance att\nWHERE att.attended_on >= '2026-01-01'\nGROUP BY 1\nORDER BY 1;",
      res: mk(["month", "sevadars", "check_ins"], months.map(function (m, i) { return [m, mv[i][0], mv[i][1]]; }), 84),
    },
    {
      id: "q-area", name: "Active sevadars by seva area",
      desc: "Head count of active sevadars in each primary seva area.",
      by: "Demo Admin", updated: "15/10/2026", rel: "1 week ago",
      sql: "SELECT a.name   AS seva_area,\n       COUNT(*) AS active_sevadars\nFROM sevadar s\nJOIN seva_area a ON a.id = s.primary_area_id\nWHERE s.status = 'ACTIVE'\nGROUP BY a.name\nORDER BY active_sevadars DESC;",
      res: mk(["seva_area", "active_sevadars"], [["Langar", 64], ["Parking", 38], ["Security", 31], ["Shoe stall", 22], ["First aid", 14], ["Sound", 9]], 41),
    },
    {
      id: "q-wwcc", name: "WWCC expiring in 60 days",
      desc: "Working With Children Checks that expire in the next 60 days.",
      by: "Gurdeep Singh", updated: "12/10/2026", rel: "10 days ago",
      sql: "SELECT p.full_name AS name,\n       s.card_id   AS card_id,\n       c.expires_on,\n       CAST(julianday(c.expires_on) - julianday('now') AS INTEGER) AS days_left\nFROM certificate c\nJOIN person p  ON p.id = c.person_id\nJOIN sevadar s ON s.person_id = p.id\nWHERE c.type_code = 'WWCC'\n  AND c.expires_on <= date('now', '+60 days')\nORDER BY c.expires_on;",
      res: mk(["name", "card_id", "expires_on", "days_left"], [
        ["Rajesh Verma", "MEL-0203", "2026-10-29", 7], ["Kamaljit Dhillon", "MEL-0164", "2026-11-04", 13],
        ["Arjun Mehta", "MEL-0517", "2026-11-18", 27], ["Priya Nair", "MEL-0655", "2026-12-02", 41],
        ["Gurdeep Singh", "MEL-0137", "2026-12-15", 54]], 63),
    },
    {
      id: "q-gender", name: "Active sevadars by gender", desc: "",
      by: "Demo Admin", updated: "02/09/2026", rel: "7 weeks ago",
      sql: "SELECT p.gender, COUNT(*) AS sevadars\nFROM sevadar s\nJOIN person p ON p.id = s.person_id\nWHERE s.status = 'ACTIVE'\nGROUP BY p.gender;",
      res: mk(["gender", "sevadars"], [["F", 98], ["M", 80]], 22),
    },
    {
      id: "q-tour", name: "Master Tour sevadars 2026",
      desc: "Active sevadars with distinct attendance days since 1 January.",
      by: "Demo Admin", updated: "20/10/2026", rel: "2 days ago",
      sql: "SELECT p.full_name AS name,\n       s.card_id   AS card_id,\n       a.name      AS seva_area,\n       p.mobile    AS phone,\n       COUNT(DISTINCT att.attended_on) AS days_attended\nFROM sevadar s\nJOIN person p    ON p.id = s.person_id\nJOIN seva_area a ON a.id = s.primary_area_id\nLEFT JOIN attendance att\n       ON att.sevadar_id = s.id\n      AND att.attended_on >= '2026-01-01'\nWHERE s.status = 'ACTIVE'\nGROUP BY 1, 2, 3, 4\nORDER BY days_attended DESC;",
      res: mk(["name", "card_id", "seva_area", "phone", "days_attended"], S.filter(function (s) { return s[5] === "ACTIVE"; }).map(function (s) { return [s[0], s[1], s[3], s[4], s[7]]; }), 118),
    },
    {
      id: "q-new", name: "New sevadars this quarter",
      desc: "Sevadars who joined since 1 July, by month.",
      by: "Gurdeep Singh", updated: "21/10/2026", rel: "Yesterday",
      sql: "SELECT strftime('%Y-%m', s.joined_on) AS month,\n       COUNT(*) AS new_sevadars\nFROM sevadar s\nWHERE s.joined_on >= '2026-07-01'\nGROUP BY 1\nORDER BY 1;",
      res: mk(["month", "new_sevadars"], [["2026-07", 9], ["2026-08", 11], ["2026-09", 7], ["2026-10", 4]], 19),
    },
  ];

  var dashboards = [
    {
      id: "overview", name: "Centre overview",
      desc: "Weekly look at attendance, coverage and certificate expiry.",
      by: "Demo Admin", created: "02/09/2026",
      tabs: [{ id: "t1", name: "Attendance" }, { id: "t2", name: "Coverage" }, { id: "t3", name: "WWCC expiry" }],
      cards: [
        { id: "c1", q: "q-month", type: "line", tab: "t1" }, { id: "c2", q: "q-area", type: "bar", tab: "t2" },
        { id: "c4", q: "q-gender", type: "pie", tab: "t2" }, { id: "c3", q: "q-wwcc", type: "table", tab: "t3" },
      ],
    },
    {
      id: "tour", name: "Master Tour 2026",
      desc: "Who is eligible for the tour and how the intake is tracking.",
      by: "Gurdeep Singh", created: "18/08/2026",
      tabs: [{ id: "t4", name: "Eligible sevadars" }, { id: "t5", name: "Intake" }],
      cards: [{ id: "c5", q: "q-tour", type: "table", tab: "t4" }, { id: "c6", q: "q-new", type: "bar", tab: "t5" }],
    },
  ];

  var schema = [
    { t: "sevadar", cols: ["id", "person_id", "card_id", "status", "primary_area_id", "joined_on"] },
    { t: "person", cols: ["id", "full_name", "gender", "birth_year", "mobile", "email"] },
    { t: "seva_area", cols: ["id", "name", "category"] },
    { t: "seva_assignment", cols: ["id", "sevadar_id", "seva_area_id", "team", "role", "starts_on", "ends_on"] },
    { t: "attendance", cols: ["id", "sevadar_id", "attended_on", "method"] },
    { t: "certificate", cols: ["id", "person_id", "type_code", "expires_on", "verified"] },
  ];

  var sample = mk(["id", "person_id", "card_id", "status", "primary_area_id", "joined_on"],
    S.slice(0, 10).map(function (s, i) { return [101 + i, 2001 + i, s[1], s[5], [3, 1, 3, 5, 3, 5, 2, 6, 1, 4][i], s[6]]; }), 12);

  var builtins = [
    { name: "Sevadar attendance report", desc: "Distinct attendance days with contact, status, card ID and seva area columns, plus CSV export.", icon: "clipboard-check" },
    { name: "Seva report", desc: "Active assignments with category, area, team, role and dynamic certificate columns.", icon: "list-checks" },
    { name: "Allocation report", desc: "Planned demand versus distinct active assignments, with CSV export and TOTAL summary.", icon: "bar-chart-3" },
    { name: "Induction compliance report", desc: "Which active sevadars have completed induction, with completion dates.", icon: "check" },
    { name: "Certificate compliance report", desc: "Certificate expiry (expired, expiring, missing) for any centre certificate type.", icon: "id-card" },
  ];

  window.SIMS_REPORTS_DATA = { mk: mk, queries: queries, dashboards: dashboards, schema: schema, sample: sample, builtins: builtins };
})();
