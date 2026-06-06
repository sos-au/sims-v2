'use client'

/**
 * Add sevadar — FULL PAGE form. Creates a new member + sevadar in one step,
 * scoped to the current centre, then opens the new profile.
 */
import * as React from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { toast } from 'sonner'
import { Icon } from '@/components/icon'
import { useCentre } from '@/components/centre-context'
import { useRegisterSevadar, type SevadarRegister } from '@/lib/people-api'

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

function Field({ label, required, children }: { label: string; required?: boolean; children: React.ReactNode }) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--ink-soft)' }}>
        {label}
        {required && <span style={{ color: 'var(--discont)' }}> *</span>}
      </span>
      {children}
    </label>
  )
}

export default function AddSevadarPage() {
  const router = useRouter()
  const { centre, centreId } = useCentre()
  const register = useRegisterSevadar()

  const [form, setForm] = React.useState<SevadarRegister>({
    centre_id: '',
    first_name: '',
    last_name: '',
    gender: 'U',
    mobile: '',
    alt_phone: '',
    email: '',
    birth_year: null,
    current_occupation: '',
    status: 'ACTIVE',
  })

  const set = (k: keyof SevadarRegister, v: string | number | null) =>
    setForm((f) => ({ ...f, [k]: v }))

  const canSave = !!centreId && !!(form.first_name ?? '').trim()

  const onSave = () => {
    if (!centreId) return toast.error('Select a centre first')
    if (!(form.first_name ?? '').trim()) return toast.error('First name is required')
    register.mutate(
      { ...form, centre_id: centreId },
      {
        onSuccess: (data) => {
          toast.success('Sevadar created')
          router.push(`/sevadars/${data.id}`)
        },
        onError: () => toast.error('Could not create sevadar'),
      }
    )
  }

  return (
    <div className="page fade-in">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/sevadars">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> All sevadars
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? '…'} Centre</div>
          <h1 className="title">Add sevadar</h1>
          <p className="subtitle">Creates a new sangat member and registers them as a sevadar.</p>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>Personal details</h2>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
          <Field label="First name" required>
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
        <Link className="btn btn-ghost" href="/sevadars">
          Cancel
        </Link>
        <button className="btn btn-primary" disabled={!canSave || register.isPending} onClick={onSave}>
          <Icon name="plus" /> {register.isPending ? 'Creating…' : 'Create sevadar'}
        </button>
      </div>
    </div>
  )
}
