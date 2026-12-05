// Onboarding: what a fresh installation still needs before it shows a result, read from what is recorded.
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { Step } from './api'
import { QueryContent } from '../../shared/layout'
import { Notice } from '../../shared/ui'

function StepRow({ step, position }: { step: Step; position: number }) {
  return (
    <li className={`grid grid-cols-[2.5rem_minmax(0,1fr)] gap-x-3 border-l-2 py-3 pl-4 ${step.done ? 'border-ok/50' : 'border-warn/50'}`}>
      <span className={`font-mono text-[18px] ${step.done ? 'text-ok' : 'text-warn'}`} aria-hidden="true">{step.done ? '✓' : position}</span>
      <div className="flex flex-col gap-1">
        <h2 className="font-medium">
          {step.title}
          <span className="ml-2 font-mono text-[11px] font-normal text-muted">{step.done ? 'done' : 'to do'}</span>
        </h2>
        <p className="text-muted">{step.detail}</p>
        {!step.done && <p className="break-words font-mono text-[12px]">{step.how}</p>}
      </div>
    </li>
  )
}

export function OnboardingPage() {
  const onboarding = useQuery({ queryKey: ['onboarding'], queryFn: api.onboarding })
  return (
    <main className="relative h-full overflow-y-auto">
      <article className="flex max-w-3xl flex-col gap-6 px-8 py-6">
        <header>
          <h1 className="text-[22px] font-semibold tracking-tight">Onboarding</h1>
          <p className="mt-1 text-muted">Each step is read from what this installation has recorded. Start with <code className="font-mono text-[12px]">make up</code>, then <code className="font-mono text-[12px]">make api</code> and <code className="font-mono text-[12px]">make worker</code>.</p>
        </header>
        <QueryContent query={onboarding}>
          {(data) => {
            const left = data.steps.filter((step) => !step.done).length
            return (
              <>
                <Notice>{left === 0 ? 'Every step is done.' : `${left} of ${data.steps.length} steps left.`} Everything here runs without a model and costs nothing.</Notice>
                <ol className="flex flex-col gap-2">
                  {data.steps.map((step, index) => <StepRow key={step.id} step={step} position={index + 1} />)}
                </ol>
              </>
            )
          }}
        </QueryContent>
      </article>
    </main>
  )
}
