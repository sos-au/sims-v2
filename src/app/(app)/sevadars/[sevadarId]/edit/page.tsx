'use client'

/**
 * Edit sevadar — FULL PAGE form (per the design rule: edit forms are pages,
 * not drawers). Loads current values, PATCHes the changed fields, returns to
 * the profile on save.
 */
import * as React from 'react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { toast } from 'sonner'
import { Icon } from '@/components/icon'
import { useSevadar } from '@/lib/people-api'
import { useUpdateSevadar, type SevadarUpdate } from '@/lib/people-api'

const inputStyle: React.CSSProperties = {
  border: '1px solid var(--line-strong)',
  borderRadius: 9,
  padding: '9px 12px',
  fontSize: 14,
  color: 'var(--ink)',
  background: 'var(--surface)',
  outline: 'none',
  width: '100%',
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--ink-soft)' }}>{label}</span>
      {children}
    </label>
  )
}

export default function EditSevadarPage() {
  const params = useParams<{ sevadarId: string }>()
  const router = useRouter()
  const { data: s, isLoading } = useSevadar(params.sevadarId)
  const update = useUpdateSevadar(params.sevadarId)

  const [form, setForm] = React.useState<SevadarUpdate>({})
  const [ready, setReady] = React.useState(false)

  // Seed the form once the sevadar loads
  React.useEffect(() => {
    if (s && !ready) {
      setForm({
        first_name: s.first_name ?? '',
        last_name: s.last_name ?? '',
        gender: s.gender ?? 'U',
        mobile: s.mobile ?? '',
        alt_phone: s.alt_phone ?? '',
        email: s.email ?? '',
        status: s.status,
        birth_year: s.birth_year ?? null,
        current_occupation: s.current_occupation ?? '',
      })
      setReady(true)
    }
  }, [s, ready])

  const set = (k: keyof SevadarUpdate, v: string | number | null) =>
    setForm((f) => ({ ...f, [k]: v }))

  const onSave = () => {
    update.mutate(form, {
      onSuccess: () => {
        toast.success('Sevadar updated')
        router.push(`/sevadars/${params.sevadarId}`)
      },
      onError: () => toast.error('Could not save changes'),
    })
  }

  if (isLoading || !ready) {
    return (
      <div className="page fade-in">
        <div className="empty card card-pad" style={{ padding: '60px 30px' }}>
          <span className="faint">Loading…</span>
        </div>
      </div>
    )
  }

  return (
    <div className="page fade-in">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href={`/sevadars/${params.sevadarId}`}>
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Back to profile
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">Edit sevadar</div>
          <h1 className="title">{[form.first_name, form.last_name].filter(Boolean).join(' ') || 'Sevadar'}</h1>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>Personal details</h2>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <Field label="First name">
            <input style={inputStyle} value={form.first_name ?? ''} onChange={(e) => set('first_name', e.target.value)} />
          </Field>
          <Field label="Last name">
            <input style={inputStyle} value={form.last_name ?? ''} onChange={(e) => set('last_name', e.target.value)} />
          </Field>
          <Field label="Gender">
            <select style={inputStyle} value={form.gender ?? 'U'} onChange={(e) => set('gender', e.target.value)}>
              <option value="M">Male</option>
              <option value="F">Female</option>
              <option value="O">Other</option>
              <option value="U">Unspecified</option>
            </select>
          </Field>
          <Field label="Birth year">
            <input
              style={inputStyle}
              type="number"
              value={form.birth_year ?? ''}
              onChange={(e) => set('birth_year', e.target.value ? Number(e.target.value) : null)}
            />
          </Field>
          <Field label="Mobile">
            <input style={inputStyle} value={form.mobile ?? ''} onChange={(e) => set('mobile', e.target.value)} />
          </Field>
          <Field label="Alternative phone">
            <input style={inputStyle} value={form.alt_phone ?? ''} onChange={(e) => set('alt_phone', e.target.value)} />
          </Field>
          <Field label="Email">
            <input style={inputStyle} value={form.email ?? ''} onChange={(e) => set('email', e.target.value)} />
          </Field>
          <Field label="Current occupation">
            <input
              style={inputStyle}
              value={form.current_occupation ?? ''}
              onChange={(e) => set('current_occupation', e.target.value)}
            />
          </Field>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>Sevadar status</h2>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <Field label="Status">
            <select style={inputStyle} value={form.status ?? 'ACTIVE'} onChange={(e) => set('status', e.target.value)}>
              <option value="ACTIVE">Active</option>
              <option value="INACTIVE">Inactive</option>
              <option value="BLOCKED">Blocked</option>
              <option value="PENDING">Pending</option>
            </select>
          </Field>
        </div>
      </div>

      {/* sticky footer */}
      <div
        className="row"
        style={{
          justifyContent: 'flex-end',
          gap: 10,
          position: 'sticky',
          bottom: 0,
          background: 'var(--paper)',
          padding: '14px 0',
          borderTop: '1px solid var(--line)',
        }}
      >
        <Link className="btn btn-ghost" href={`/sevadars/${params.sevadarId}`}>
          Cancel
        </Link>
        <button className="btn btn-primary" disabled={update.isPending} onClick={onSave}>
          <Icon name="check" /> {update.isPending ? 'Saving…' : 'Save changes'}
        </button>
      </div>
    </div>
  )
}
