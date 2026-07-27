'use client'

/**
 * Add / Edit seva — a Dialog (no drawers) with a dependent seva-area picker
 * (Category -> Area -> Sub-area leaf), a Role select, a start date, and — in
 * edit mode — an end date + status select.
 *
 * The sub-area is the leaf `seva_area_id` sent to the API. Admin-noise
 * categories (Attendance Register, Master Tour) are excluded from the picker.
 * On save the dialog creates (POST) or updates (PATCH), toasts, and closes;
 * the list refreshes via the mutation's query invalidation.
 */
import * as React from 'react'
import { toast } from 'sonner'
import { Icon } from '@/components/icon'
import { inputStyle } from '@/components/primitives'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { useSevaAreaFullTree } from '@/lib/areas-api'
import { useCreateSeva, useUpdateSeva } from '@/lib/seva-api'
import type { SevaAreaNode, SevaRecord } from '@/lib/api-types'

/**
 * Admin-noise names — never offered in the picker, at either the category or
 * area level. "Attendance Register" is a depth-1 area under Administration;
 * "Master Tour" is a depth-0 category.
 */
const EXCLUDED_NAMES = new Set(['Attendance Register', 'Master Tour'])

/** Role options: ground label -> enum value. */
const ROLE_OPTIONS: { value: string; label: string }[] = [
  { value: 'SEVADAR', label: 'Sevadar' },
  { value: 'COORDINATOR', label: 'Coordinator' },
  { value: 'ASSISTANT_COORDINATOR', label: 'Second Incharge' },
  { value: 'LEAD', label: 'Head Sevadar' },
]

const STATUS_OPTIONS: { value: string; label: string }[] = [
  { value: 'ACTIVE', label: 'Active' },
  { value: 'INACTIVE', label: 'Inactive' },
  { value: 'CLOSED', label: 'Closed' },
]

function todayISO(): string {
  return new Date().toISOString().slice(0, 10)
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--ink-soft)' }}>{label}</span>
      {children}
    </label>
  )
}

function errDetail(e: unknown, fallback: string): string {
  return (
    (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? fallback
  )
}

export function SevaDialog({
  open,
  onOpenChange,
  sevadarId,
  /** Present => edit mode; absent => add mode. */
  seva,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  sevadarId: string
  seva?: SevaRecord | null
}) {
  const isEdit = !!seva
  const { data: tree = [] } = useSevaAreaFullTree()
  const create = useCreateSeva(sevadarId)
  const update = useUpdateSeva(sevadarId)
  const saving = create.isPending || update.isPending

  // Picker selections (by node id). The leaf id is the seva_area_id we submit.
  const [categoryId, setCategoryId] = React.useState('')
  const [areaId, setAreaId] = React.useState('')
  const [leafId, setLeafId] = React.useState('')
  const [role, setRole] = React.useState('SEVADAR')
  const [startDate, setStartDate] = React.useState('')
  const [endDate, setEndDate] = React.useState('')
  const [statusVal, setStatusVal] = React.useState('ACTIVE')

  // Categories offered (admin noise excluded).
  const categories = React.useMemo(
    () => tree.filter((c) => !EXCLUDED_NAMES.has(c.name)),
    [tree]
  )
  const areas: SevaAreaNode[] = React.useMemo(
    () =>
      (categories.find((c) => c.id === categoryId)?.children ?? []).filter(
        (a) => !EXCLUDED_NAMES.has(a.name)
      ),
    [categories, categoryId]
  )
  const subAreas: SevaAreaNode[] = React.useMemo(
    () => areas.find((a) => a.id === areaId)?.children ?? [],
    [areas, areaId]
  )

  // Seed the form whenever the dialog opens (or the target seva changes).
  // In edit mode, resolve the leaf's ancestors from the tree so all three
  // selects show the existing area.
  const seeded = React.useRef(false)
  React.useEffect(() => {
    if (!open) {
      seeded.current = false
      return
    }
    if (seeded.current) return
    // Wait for the tree before seeding an edit (need it to resolve ancestors).
    if (isEdit && tree.length === 0) return

    if (isEdit && seva) {
      setRole(seva.role)
      setStartDate(seva.start_date ?? '')
      setEndDate(seva.end_date ?? '')
      setStatusVal(seva.status)
      // Resolve category/area ids by walking the tree to the leaf.
      let foundCat = ''
      let foundArea = ''
      for (const c of tree) {
        for (const a of c.children ?? []) {
          for (const sub of a.children ?? []) {
            if (sub.id === seva.seva_area_id) {
              foundCat = c.id
              foundArea = a.id
            }
          }
        }
      }
      setCategoryId(foundCat)
      setAreaId(foundArea)
      setLeafId(seva.seva_area_id)
    } else {
      setRole('SEVADAR')
      setStartDate(todayISO())
      setEndDate('')
      setStatusVal('ACTIVE')
      setCategoryId('')
      setAreaId('')
      setLeafId('')
    }
    seeded.current = true
  }, [open, isEdit, seva, tree])

  const onCategory = (id: string) => {
    setCategoryId(id)
    setAreaId('')
    setLeafId('')
  }
  const onArea = (id: string) => {
    setAreaId(id)
    setLeafId('')
  }

  const onSave = () => {
    if (!leafId) {
      toast.error('Pick a category, area and sub-area')
      return
    }
    if (isEdit && seva) {
      update.mutate(
        {
          sevaId: seva.id,
          body: {
            seva_area_id: leafId,
            role,
            start_date: startDate || null,
            end_date: endDate || null,
            status: statusVal,
          },
        },
        {
          onSuccess: () => {
            toast.success('Seva updated')
            onOpenChange(false)
          },
          onError: (e) => toast.error(errDetail(e, 'Could not update the seva')),
        }
      )
    } else {
      create.mutate(
        { seva_area_id: leafId, role, start_date: startDate || null },
        {
          onSuccess: () => {
            toast.success('Seva added')
            onOpenChange(false)
          },
          onError: (e) => toast.error(errDetail(e, 'Could not add the seva')),
        }
      )
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent showCloseButton={false} className="p-0 sm:max-w-[560px] overflow-hidden gap-0">
        {/* header */}
        <div className="card-pad" style={{ borderBottom: '1px solid var(--line)' }}>
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <div>
              <h2 className="sec" style={{ fontSize: 17 }}>
                {isEdit ? 'Edit seva' : 'Add seva'}
              </h2>
              <div className="sec-sub" style={{ marginTop: 3 }}>
                {isEdit
                  ? 'Update this seva assignment'
                  : 'Assign a new seva — the event is matched automatically'}
              </div>
            </div>
            <button className="icon-btn" onClick={() => onOpenChange(false)} aria-label="Close">
              <Icon name="x" />
            </button>
          </div>
        </div>

        {/* body */}
        <div className="card-pad" style={{ maxHeight: '65vh', overflowY: 'auto' }}>
          <div className="col" style={{ gap: 14 }}>
            <Field label="Category">
              <select style={inputStyle} value={categoryId} onChange={(e) => onCategory(e.target.value)}>
                <option value="">Select category…</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </Field>

            <Field label="Area">
              <select
                style={inputStyle}
                value={areaId}
                onChange={(e) => onArea(e.target.value)}
                disabled={!categoryId}
              >
                <option value="">{categoryId ? 'Select area…' : 'Pick a category first'}</option>
                {areas.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </Field>

            <Field label="Sub-area">
              <select
                style={inputStyle}
                value={leafId}
                onChange={(e) => setLeafId(e.target.value)}
                disabled={!areaId}
              >
                <option value="">{areaId ? 'Select sub-area…' : 'Pick an area first'}</option>
                {subAreas.map((sub) => (
                  <option key={sub.id} value={sub.id}>
                    {sub.name}
                  </option>
                ))}
              </select>
            </Field>

            <Field label="Role">
              <select style={inputStyle} value={role} onChange={(e) => setRole(e.target.value)}>
                {ROLE_OPTIONS.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </Field>

            <div
              style={{
                display: 'grid',
                gridTemplateColumns: isEdit ? '1fr 1fr' : '1fr',
                gap: 14,
              }}
            >
              <Field label="Start date">
                <input
                  style={inputStyle}
                  type="date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                />
              </Field>
              {isEdit && (
                <Field label="End date">
                  <input
                    style={inputStyle}
                    type="date"
                    value={endDate}
                    onChange={(e) => setEndDate(e.target.value)}
                  />
                </Field>
              )}
            </div>

            {isEdit && (
              <Field label="Status">
                <select
                  style={inputStyle}
                  value={statusVal}
                  onChange={(e) => setStatusVal(e.target.value)}
                >
                  {STATUS_OPTIONS.map((st) => (
                    <option key={st.value} value={st.value}>
                      {st.label}
                    </option>
                  ))}
                </select>
              </Field>
            )}
          </div>
        </div>

        {/* footer */}
        <div className="card-pad" style={{ borderTop: '1px solid var(--line)' }}>
          <div className="row" style={{ justifyContent: 'flex-end', gap: 10 }}>
            <button className="btn btn-ghost" onClick={() => onOpenChange(false)} disabled={saving}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={onSave} disabled={saving}>
              <Icon name="check" /> {saving ? 'Saving…' : isEdit ? 'Save changes' : 'Add seva'}
            </button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
