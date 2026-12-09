"use client";

import { SectionSurface as SimsSectionSurface } from "@/components/ui/material-controls";
import { useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useCentre } from "@/components/centre-context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { normalizeApiError } from "@/lib/api-error";
import type { TourEoiSettings, TourEoiLocationMapping } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { queryKeys } from "@/lib/query-keys";
import { mayManageTourEoiFeed } from "@/lib/tour-eoi";
import {
  saveTourEoiSettings,
  useTourEoiSettings,
} from "@/lib/tour-eoi-settings-api";

// Stable row keys keep unsaved text attached to its location when reordering.
function LocationMappings({ initial }: { initial: TourEoiLocationMapping[] }) {
  const { centres } = useCentre();
  const [rows, setRows] = useState(() =>
    initial.map((row, id) => ({ ...row, id })),
  );
  const nextId = useRef(initial.length);

  function moveUp(index: number) {
    const next = [...rows];
    [next[index - 1], next[index]] = [next[index], next[index - 1]];
    setRows(next);
  }
  return (
    <fieldset className="grid gap-3">
      <legend className="settings-section-title">Location mapping</legend>
      <p className="settings-help m-0">
        Match each location on the EOI form to its SIMS centre. The first
        location is the default on the Tour EOIs page.
      </p>
      <datalist id="feed-centres">
        {centres
          .filter((c) => c.is_active)
          .map((c) => (
            <option key={c.id} value={c.code}>
              {c.name}
            </option>
          ))}
      </datalist>
      {rows.map((row, index) => (
        <div
          key={row.id}
          className="grid gap-2 border-b py-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
        >
          <label className="settings-field">
            <span>Location {index + 1}</span>
            <Input
              className="settings-input"
              name="location"
              defaultValue={row.location}
              required
              maxLength={64}
              placeholder="melbourne"
              spellCheck={false}
            />
          </label>
          <label className="settings-field">
            <span>SIMS centre code {index + 1}</span>
            <Input
              className="settings-input"
              name="centre_code"
              defaultValue={row.centre_code}
              required
              maxLength={10}
              list="feed-centres"
              spellCheck={false}
            />
          </label>
          <div className="flex flex-wrap gap-1">
            <Button
              type="button"
              variant="outline"
              disabled={index === 0}
              aria-label={`Move location ${index + 1} up`}
              onClick={() => moveUp(index)}
            >
              Move up
            </Button>
            <Button
              type="button"
              variant="ghost"
              aria-label={`Remove location ${index + 1}`}
              onClick={() => setRows(rows.filter((r) => r.id !== row.id))}
            >
              Remove
            </Button>
          </div>
        </div>
      ))}
      <div>
        <Button
          type="button"
          variant="outline"
          disabled={rows.length >= 100}
          onClick={() =>
            setRows([
              ...rows,
              { id: nextId.current++, location: "", centre_code: "" },
            ])
          }
        >
          Add location
        </Button>
      </div>
    </fieldset>
  );
}

function FeedForm({
  settings: initial,
  onSaved,
  onReload,
  reloading,
  canRead,
}: {
  settings: TourEoiSettings;
  onSaved: () => void;
  onReload: () => void;
  reloading: boolean;
  canRead: boolean;
}) {
  // Pin the revision to the values this editor opened, even if the query
  // refreshes in the background. Only a successful save or deliberate reload
  // mounts a new editor with a new baseline.
  const [settings] = useState(initial);
  const qc = useQueryClient();
  const keyInput = useRef<HTMLInputElement>(null);
  const [clearKey, setClearKey] = useState(false);
  const [syncEnabled, setSyncEnabled] = useState(settings.sync_enabled);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || conflict) return;
    const fields = new FormData(event.currentTarget);
    const codes = fields.getAll("centre_code");
    const locations = fields.getAll("location").map((value, i) => ({
      location: String(value).trim().toLowerCase(),
      centre_code: String(codes[i] ?? "")
        .trim()
        .toUpperCase(),
    }));
    if (!locations.length)
      return setError("Add at least one tour location and its SIMS centre.");
    if (new Set(locations.map((r) => r.location)).size !== locations.length)
      return setError("Each tour location can only appear once.");
    const url = String(fields.get("api_url") ?? "")
      .trim()
      .replace(/\/+$/, "");
    const key = keyInput.current?.value.trim() ?? "";
    if (
      settings.has_api_key &&
      url !== settings.api_url.replace(/\/+$/, "") &&
      !key &&
      !clearKey
    )
      return setError(
        "Enter a new key for the changed feed URL, or select Remove saved key.",
      );
    const enabled = syncEnabled && !clearKey;
    if (enabled && (!url || (!key && !settings.has_api_key)))
      return setError(
        "Enter a feed URL and API key before enabling scheduled sync.",
      );
    setError("");
    setSaving(true);
    // The key is unnamed (excluded from FormData) and never stored in React state.
    if (keyInput.current) keyInput.current.value = "";
    try {
      const saved = await saveTourEoiSettings({
        expected_revision: settings.revision,
        api_url: url,
        clear_api_key: clearKey,
        ...(!clearKey && key ? { api_key: key } : {}),
        location_centres: locations,
        include_guests: fields.has("include_guests"),
        sync_enabled: enabled,
        interval_minutes: Number(fields.get("interval_minutes")),
      });
      await qc.cancelQueries({
        queryKey: queryKeys.tourEoiSettings,
        exact: true,
      });
      qc.setQueryData(queryKeys.tourEoiSettings, saved);
      onSaved();
      void qc.invalidateQueries({ queryKey: queryKeys.tourEoi.all });
      feedback.success("Tour EOI feed settings saved.");
    } catch (err) {
      const fallback =
        "Could not save feed settings. Check the connection and try again.";
      const { description, status } = normalizeApiError(err, {
        title: "Could not save feed settings",
        description: fallback,
      });
      if (status === 409) {
        setConflict(true);
        return;
      }
      // Never display a submitted credential, even if a proxy echoes it back.
      setError(
        (key && description.includes(key)) || /teoi_/i.test(description)
          ? fallback
          : description,
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} onChange={() => setError("")}>
      <fieldset disabled={saving || conflict} className="grid gap-6">
        <div className="grid gap-3">
          <h2 className="settings-section-title">Connection</h2>
          <p className="settings-help m-0">
            {settings.source === "deployment"
              ? "Using deployment defaults. Saving here makes SIMS the source of these settings."
              : "These settings are saved in SIMS and apply across all centres."}
          </p>
          <label className="settings-field">
            <span>Feed URL</span>
            <Input
              name="api_url"
              type="url"
              className="settings-input"
              defaultValue={settings.api_url}
              maxLength={512}
              placeholder="https://tour-eoi.azurewebsites.net"
              spellCheck={false}
              aria-describedby="url-help"
            />
          </label>
          <p className="settings-help m-0" id="url-help">
            Use https://tour-eoi.azurewebsites.net or the feed URL approved for
            this deployment.
          </p>
          <label className="settings-field">
            <span>
              {settings.has_api_key ? "Replacement API key" : "API key"}
            </span>
            <Input
              type="password"
              ref={keyInput}
              className="settings-input"
              disabled={clearKey}
              autoComplete="new-password"
              spellCheck={false}
              aria-describedby="key-help"
            />
          </label>
          <p className="settings-help m-0" id="key-help">
            {settings.has_api_key
              ? "A key is stored. Leave this blank to keep it."
              : "No key is configured. Get the integration key from the Tour EOI service."}
          </p>
          {settings.has_api_key && (
            <label className="tap-label flex items-center gap-2">
              <input
                type="checkbox"
                checked={clearKey}
                onChange={(ev) => {
                  setClearKey(ev.target.checked);
                  if (keyInput.current) keyInput.current.value = "";
                }}
              />
              Remove saved key and stop sync on save
            </label>
          )}
        </div>
        <LocationMappings initial={settings.location_centres} />
        <fieldset className="grid gap-3">
          <legend className="settings-section-title">Sync options</legend>
          <label className="tap-label flex items-center gap-2">
            <input
              name="include_guests"
              type="checkbox"
              defaultChecked={settings.include_guests}
              aria-describedby="guest-help"
            />{" "}
            Include guest EOIs
          </label>
          <p className="settings-help m-0" id="guest-help">
            The feed key must have permission to read guest submissions in the
            Tour EOI service.
          </p>
          <label className="tap-label flex items-center gap-2">
            <input
              type="checkbox"
              disabled={clearKey}
              checked={!clearKey && syncEnabled}
              onChange={(ev) => setSyncEnabled(ev.target.checked)}
            />{" "}
            Enable scheduled sync
          </label>
          <label className="settings-field">
            <span>Sync interval (minutes)</span>
            <Input
              name="interval_minutes"
              type="number"
              className="settings-input max-w-32"
              defaultValue={settings.interval_minutes}
              required
              min={15}
              max={1440}
              step={1}
              aria-describedby="interval-help"
            />
          </label>
          <p className="settings-help m-0" id="interval-help">
            Choose a whole number from 15 to 1,440 minutes.
          </p>
        </fieldset>
        {error && (
          <p role="alert" className="m-0 text-destructive">
            {error}
          </p>
        )}
        <div>
          <p className="settings-help m-0">
            Saving does not fetch EOIs.
            {canRead && (
              <>
                {" "}
                <Link className="underline" href="/tour-eoi">
                  Open Tour EOIs
                </Link>{" "}
                to see sync status and refresh if you have sync permission.
              </>
            )}
          </p>
          <Button
            type="submit"
            disabled={saving || conflict}
            className="settings-action"
          >
            {saving ? "Saving…" : "Save feed settings"}
          </Button>
        </div>
      </fieldset>
      {conflict && (
        <div className="mt-4 grid gap-2">
          <p role="alert" className="m-0">
            Another administrator changed these settings. Reload to discard your
            unsaved edits and review the latest settings before saving.
          </p>
          <div>
            <Button
              type="button"
              variant="outline"
              disabled={reloading}
              onClick={onReload}
            >
              {reloading ? "Reloading…" : "Reload settings"}
            </Button>
          </div>
        </div>
      )}
    </form>
  );
}

export default function TourEoiSettingsPage() {
  const { user, isLoading, can } = useCurrentUser();
  const permitted = mayManageTourEoiFeed(user);
  const settings = useTourEoiSettings(!isLoading && permitted);
  const [formVersion, setFormVersion] = useState(0);
  const forbidden =
    (settings.error as { response?: { status?: number } } | null)?.response
      ?.status === 403;
  return (
    <div className="page fade-in field-sheet field-sheet-list settings-detail-page">
      <div className="page-head">
        <div>
          <h1 className="title">Tour EOI feed</h1>
          <p className="subtitle settings-detail-intro">
            Configure how SIMS imports tour expressions of interest.
          </p>
        </div>
      </div>
      <SimsSectionSurface className="settings-detail-card card card-pad max-w-[760px]">
        {isLoading ? (
          <p role="status">Checking access…</p>
        ) : !permitted || forbidden ? (
          <p role="alert">
            Only a national administrator can manage the Tour EOI feed.
          </p>
        ) : settings.isLoading ? (
          <p role="status">Loading feed settings…</p>
        ) : settings.isError || !settings.data ? (
          <div>
            <p role="alert">Could not load the feed settings.</p>
            <Button
              type="button"
              variant="outline"
              onClick={() => void settings.refetch()}
            >
              Try again
            </Button>
          </div>
        ) : (
          <FeedForm
            key={formVersion}
            settings={settings.data}
            onSaved={() => setFormVersion((v) => v + 1)}
            onReload={() => {
              void settings.refetch().then((result) => {
                if (result.isSuccess) setFormVersion((v) => v + 1);
              });
            }}
            reloading={settings.isFetching}
            canRead={can("tour_eoi.read")}
          />
        )}
      </SimsSectionSurface>
    </div>
  );
}
