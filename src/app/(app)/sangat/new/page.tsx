'use client'

/**
 * Add member — FULL PAGE form. Mirrors the Add sevadar page. Creates a new
 * sangat member scoped to the current centre, then opens the new profile.
 */
import * as React from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { toast } from 'sonner'
import { Icon } from '@/components/icon'
import { useCentre } from '@/components/centre-context'
import { useCreateMember, type MemberCreate } from '@/lib/sangat-api'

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

export default function AddMemberPage() {
  const router = useRouter()
  const { centre, centreId } = useCentre()
  const create = useCreateMember()

  const [form, setForm] = React.useState<MemberCreate>({
    centre_id: '',
    first_name: '',
    last_name: '',
    gender: 'U',
    mobile: '',
    alt_phone: '',
    email: '',
    suburb: '',
  })

  const set = (k: keyof MemberCreate, v: string | null) =>
    setForm((f) => ({ ...f, [k]: v }))

  const canSave = !!centreId && !!(form.first_name ?? '').trim()

  const onSave = () => {
    if (!centreId) return toast.error('Select a centre first')
    if (!(form.first_name ?? '').trim()) return toast.error('First name is required')
    create.mutate(
      { ...form, centre_id: centreId },
      {
        onSuccess: (data) => {
          toast.success('Member created')
          router.push(`/sangat/${data.id}`)
        },
        onError: () => toast.error('Could not create member'),
      }
    )
  }

  return (
    <div className="page fade-in">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/sangat">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Sangat
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? '…'} Centre</div>
          <h1 className="title">Add member</h1>
          <p className="subtitle">Creates a new member of the sangat for this centre.</p>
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
          <Field label="Suburb">
            <input style={inputStyle} value={form.suburb ?? ''} onChange={(e) => set('suburb', e.target.value)} />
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
        <Link className="btn btn-ghost" href="/sangat">
          Cancel
        </Link>
        <button className="btn btn-primary" disabled={!canSave || create.isPending} onClick={onSave}>
          <Icon name="plus" /> {create.isPending ? 'Creating…' : 'Create member'}
        </button>
      </div>
    </div>
  )
}
