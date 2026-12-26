/** Shared TanStack Query keys. Keep dependent invalidations on these factories. */
export const queryKeys = {
  currentUser: ["current-user"] as const,
  centres: ["centres"] as const,
  mfaStatus: ["mfa-status"] as const,
  users: ["users"] as const,
  roleAssigneesBase: ["role-assignees"] as const,
  roleAssignees: (search = "", offset = 0) =>
    ["role-assignees", search, offset] as const,
  userDirectoryBase: ["user-directory"] as const,
  userProvisioningCentres: ["user-provisioning-centres"] as const,
  userDirectory: (search = "", offset = 0) =>
    ["user-directory", search, offset] as const,
  userRoles: (userId: string | undefined) => ["user-roles", userId] as const,
  roleCatalogue: ["role-catalogue"] as const,
  identifierSearch: (
    centreId: string | null,
    entityType: string,
    term: string,
  ) => ["identifier-search", centreId, entityType, term] as const,

  sangats: {
    all: ["sangats"] as const,
    list: (
      centreId: string | null,
      search: string,
      filter: string,
      gender: string,
      status: string,
      suburb: string,
      onWaitlist: boolean | string,
      contactable: boolean | string,
      onePerFamily: boolean,
      offset: number,
      limit: number,
    ) =>
      [
        "sangats",
        centreId,
        search,
        filter,
        gender,
        status,
        suburb,
        onWaitlist,
        contactable,
        onePerFamily,
        offset,
        limit,
      ] as const,
  },
  sangatAll: ["sangat"] as const,
  sangat: (sangatId: string | undefined) => ["sangat", sangatId] as const,
  families: (centreId: string | null, search: string, limit: number | string) =>
    ["families", centreId, search, limit] as const,
  familiesAll: ["families"] as const,
  familySuburbs: (centreId: string | null) =>
    ["family-suburbs", centreId] as const,
  familySuburbsAll: ["family-suburbs"] as const,
  phoneTree: {
    all: ["phone-tree"] as const,
    campaigns: (centreId: string | null) =>
      ["phone-tree", "campaigns", centreId] as const,
    campaign: (campaignId: string | undefined) =>
      ["phone-tree", "campaign", campaignId] as const,
    assignments: (
      campaignId: string,
      search: string,
      offset: number,
      limit: number,
    ) =>
      ["phone-tree", "assignments", campaignId, search, offset, limit] as const,
  },

  sevadars: {
    all: ["sevadars"] as const,
    list: (
      centreId: string | null,
      category: string,
      search: string,
      status: string,
      gender: string,
      initiated: boolean | string,
      sevaAreaId: string,
      minAge: number | string,
      maxAge: number | string,
      offset: number,
      limit: number,
    ) =>
      [
        "sevadars",
        centreId,
        category,
        search,
        status,
        gender,
        initiated,
        sevaAreaId,
        minAge,
        maxAge,
        offset,
        limit,
      ] as const,
  },
  sevadarAll: ["sevadar"] as const,
  sevadar: (sevadarId: string | undefined) => ["sevadar", sevadarId] as const,
  languageCatalog: ["language-catalog"] as const,
  certTypeCatalog: (centreId: string | null | undefined) =>
    ["cert-type-catalog", centreId] as const,
  sevadarDocuments: (sevadarId: string) =>
    ["sevadar-documents", sevadarId] as const,
  sevadarDocumentTypes: ["sevadar-document-types"] as const,
  sevadarDocumentTypesList: (
    centreId: string | null | undefined,
    includeInactive: boolean,
  ) => ["sevadar-document-types", centreId, includeInactive] as const,
  sevadarDocumentChecklist: (sevadarId: string | undefined) =>
    ["sevadar-document-checklist", sevadarId] as const,
  sevadarPlacements: (sevadarId: string) =>
    ["sevadar-placements", sevadarId] as const,
  sevadarPlacementEligibleCentres: (sevadarId: string) =>
    ["sevadar-placement-eligible-centres", sevadarId] as const,
  hostedGuests: (centreId: string) => ["hosted-guests", centreId] as const,
  temporarySubjectsAll: ["temporary-subjects"] as const,
  temporarySubjects: (centreId: string) =>
    ["temporary-subjects", centreId] as const,
  attendanceIntake: {
    all: ["attendance-intake"] as const,
    summary: () => ["attendance-intake", "summary"] as const,
    peopleAll: () => ["attendance-intake", "people"] as const,
    people: (view: string, offset: number) =>
      ["attendance-intake", "people", view, offset] as const,
    person: (personKey: string) =>
      ["attendance-intake", "people", "person", personKey] as const,
    batches: () => ["attendance-intake", "batches"] as const,
    peopleTableAll: () => ["attendance-intake", "people-table"] as const,
    peopleTable: (filters: object, page: number) =>
      ["attendance-intake", "people-table", filters, page] as const,
    recordsAll: () => ["attendance-intake", "records"] as const,
    records: (filters: object) =>
      ["attendance-intake", "records", filters] as const,
    actions: () => ["attendance-intake", "actions"] as const,
    sevadarSearch: (q: string) =>
      ["attendance-intake", "sevadar-search", q] as const,
  },

  idCards: {
    all: ["id-cards"] as const,
    list: (
      centreId: string,
      sevadarId: string,
      statuses: readonly string[],
      q: string,
      limit: number,
      offset: number,
    ) => ["id-cards", centreId, sevadarId, statuses, q, limit, offset] as const,
    historyAll: ["id-card-history"] as const,
    history: (sevadarId: string | null) =>
      ["id-card-history", sevadarId] as const,
    qrImage: (cardId: string | null) => ["id-card-qr-image", cardId] as const,
    qrImageAll: ["id-card-qr-image"] as const,
  },

  attendance: {
    all: ["attendance"] as const,
    todayAll: ["attendance-today"] as const,
    dashboardAll: ["attendance-dashboard"] as const,
    history: (
      sevadarId: string | undefined,
      limit: number,
      offset: number,
      from: string,
      to: string,
    ) => ["attendance", sevadarId, limit, offset, from, to] as const,
    today: (sevadarId: string | undefined) =>
      ["attendance-today", sevadarId] as const,
    dashboard: (
      centreId: string | null,
      from: string,
      to: string,
      sevaAreaId: string,
      sevadarId: string,
      category: string,
      eventTypeId = "",
    ) =>
      [
        "attendance-dashboard",
        centreId,
        from,
        to,
        sevaAreaId,
        sevadarId,
        category,
        eventTypeId,
      ] as const,
  },
  attendanceReview: {
    all: ["attendance-review"] as const,
    list: (view: string, centreId: string | null, offset: number) =>
      ["attendance-review", "list", view, centreId, offset] as const,
    count: ["attendance-review", "count"] as const,
    queueOn: ["attendance-review", "queue-on"] as const,
    settings: ["attendance-review", "settings"] as const,
  },
  attendanceReport: (
    centreId: string | null,
    search: string,
    dateFrom: string,
    dateTo: string,
    year: number | string,
    quarter: string,
    weekday: string,
    eventTypeId: string,
    category: string,
    sevaAreaId: string,
    limit: number,
  ) =>
    [
      "sevadar-attendance-report",
      centreId,
      search,
      dateFrom,
      dateTo,
      year,
      quarter,
      weekday,
      eventTypeId,
      category,
      sevaAreaId,
      limit,
    ] as const,
  sangatAttendance: {
    all: ["sangat-attendance"] as const,
    list: (
      centreId: string | null,
      from: string,
      to: string,
      offset: number,
      limit: number,
    ) => ["sangat-attendance", centreId, from, to, offset, limit] as const,
  },
  waitlist: {
    all: ["waitlist"] as const,
    entriesAll: ["waitlist-entry"] as const,
    entry: (entryId: string | undefined) =>
      ["waitlist-entry", entryId] as const,
    allocated: ["waitlist-allocated"] as const,
    list: (
      centreId: string | null,
      search: string,
      status: string,
      wednesdayAvailable: boolean | string,
      isAvailable: boolean | string,
      transportMode: string,
      assignedCallerId: string,
      year: number | string,
      birthYear: number | string,
      offset: number,
      limit: number,
    ) =>
      [
        "waitlist",
        centreId,
        search,
        status,
        wednesdayAvailable,
        isAvailable,
        transportMode,
        assignedCallerId,
        year,
        birthYear,
        offset,
        limit,
      ] as const,
  },
  callersBase: ["callers"] as const,
  callers: (centreId: string | null = null) => ["callers", centreId] as const,

  rotation: {
    all: ["rotation"] as const,
    cycles: (centreId: string) => ["rotation", "cycles", centreId] as const,
    cycle: (cycleId: string) => ["rotation", "cycle", cycleId] as const,
    proposals: (cycleId: string) => ["rotation", "proposals", cycleId] as const,
    categories: ["rotation", "categories"] as const,
  },

  allocation: {
    reportAll: ["allocation-report"] as const,
    report: (
      centreId: string | null,
      eventId: string,
      categoryId: string,
      areaId: string,
      subAreaId: string,
      limit: number,
      view: {
        userId: string;
        tourPlanner: boolean;
        readScope: string | string[];
        peopleScope: string | string[];
      } | null,
    ) =>
      [
        "allocation-report",
        centreId,
        eventId,
        categoryId,
        areaId,
        subAreaId,
        limit,
        view,
      ] as const,
    reportEvents: (centreId: string | null, includeInactive = false) =>
      ["allocation-events", centreId, includeInactive] as const,
    demand: (centreId: string | null) => ["seva-demand", centreId] as const,
  },

  events: {
    all: ["events"] as const,
    list: (
      centreId: string | null,
      includeInactive: boolean,
      offset: number,
      limit: number,
    ) => ["events", centreId, includeInactive, offset, limit] as const,
  },
  auditFilterOptions: ["audit-log", "filter-options"] as const,
  auditLog: (
    centreId: string,
    entityType: string,
    entityReference: string,
    eventClass: string,
    action: string,
    source: string,
    correlationId: string,
    limit: number,
    offset: number,
    snapshotAt: string,
  ) =>
    [
      "audit-log",
      centreId,
      entityType,
      entityReference,
      eventClass,
      action,
      source,
      correlationId,
      limit,
      offset,
      snapshotAt,
    ] as const,

  seva: (sevadarId: string | undefined) => ["seva", sevadarId] as const,
  sevaReport: (
    centreId: string | null,
    categoryId: string,
    areaId: string,
    subAreaId: string,
    role: string,
    eventId: string,
    limit: number,
  ) =>
    [
      "seva-report",
      centreId,
      categoryId,
      areaId,
      subAreaId,
      role,
      eventId,
      limit,
    ] as const,
  compliance: (
    centreId: string | null,
    certificateTypeId: string,
    leadDays: number,
    inductionStatus: string,
    certificateStatus: string,
  ) =>
    [
      "compliance-report",
      centreId,
      certificateTypeId,
      leadDays,
      inductionStatus,
      certificateStatus,
    ] as const,
  complianceSummary: (centreId: string | null, certificateTypeId: string) =>
    ["compliance-summary", centreId, certificateTypeId] as const,
  inductionReport: (centreId: string | null, inductionStatus: string) =>
    ["induction-report", centreId, inductionStatus] as const,
  certificateReport: (
    centreId: string | null,
    certificateTypeId: string,
    leadDays: number,
    certificateStatus: string,
  ) =>
    [
      "certificate-report",
      centreId,
      certificateTypeId,
      leadDays,
      certificateStatus,
    ] as const,

  areas: {
    all: ["seva-areas"] as const,
    tree: (category: string, eventType: string) =>
      ["seva-areas", category, eventType] as const,
    full: (eventType: string) => ["seva-areas", "all", eventType] as const,
    admin: ["seva-areas", "admin-all"] as const,
    eventTypes: ["seva-area-event-types"] as const,
  },
  suburbs: (state: string) => ["suburbs", state] as const,
  suburbsManage: (state: string) => ["suburbs-manage", state] as const,
  suburbsManageAll: ["suburbs-manage"] as const,
  certificateTypes: (
    centreId: string | null | undefined,
    includeInactive: boolean,
  ) => ["certificate-types", centreId, includeInactive] as const,
  certificateTypesAll: ["certificate-types"] as const,
  checkInRulesAll: ["check-in-rules"] as const,
  checkInRules: (centreId: string | null | undefined) =>
    ["check-in-rules", centreId] as const,
  todaysCount: {
    all: ["todays-count"] as const,
    counts: () => ["todays-count", "counts"] as const,
    breakdown: (slotMinutes: number) =>
      ["todays-count", "breakdown", slotMinutes] as const,
  },

  reportsDashboard: {
    queries: ["reports-dashboard-queries"] as const,
    query: (id: string | undefined) => ["reports-dashboard-query", id] as const,
    dashboards: ["reports-dashboard-dashboards"] as const,
    dashboard: (id: string | undefined) => ["reports-dashboard", id] as const,
    schema: ["reports-dashboard-schema"] as const,
  },
  tourEoi: {
    all: ["tour-eoi"] as const,
    startedAllocations: ["tour-eoi", "started-allocations"] as const,
    sevadars: (
      search: string,
      eoi: string,
      matchStatus: string,
      availability: string,
      sevaCategory: string,
      sevaArea: string,
      sevaSubArea: string,
      attendanceDay: string,
      attendancePeriod: string,
      attendanceFrom: string,
      attendanceTo: string,
      attendanceMin: number | null,
      attendanceMax: number | null,
      lastTour: string,
      ageBand: string,
      ageMin: number | null,
      ageMax: number | null,
      gender: string,
      answers: string,
      sort: string,
      offset: number,
      limit: number,
    ) =>
      [
        "tour-eoi",
        "sevadars",
        search,
        eoi,
        matchStatus,
        availability,
        sevaCategory,
        sevaArea,
        sevaSubArea,
        attendanceDay,
        attendancePeriod,
        attendanceFrom,
        attendanceTo,
        attendanceMin,
        attendanceMax,
        lastTour,
        ageBand,
        ageMin,
        ageMax,
        gender,
        answers,
        sort,
        offset,
        limit,
      ] as const,
    coverage: ["tour-eoi", "coverage"] as const,
  },
  tourEoiSettings: ["tour-eoi-settings"] as const,
} as const;
