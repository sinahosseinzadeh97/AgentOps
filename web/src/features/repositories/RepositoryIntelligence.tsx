import type { Command, Evidence, FixCandidate, Profile, Repository } from './api'
import { DataTable, Section, TextList } from '../../shared/layout'

type EvidenceSectionProps = { title: string; items: Evidence[]; empty: string }

function EvidenceSection({ title, items, empty }: EvidenceSectionProps) {
  return (
    <Section title={title}>
      {items.length === 0 ? (
        <p className="text-muted">{empty}</p>
      ) : (
        <DataTable headings={['Name', 'Evidence']}>
          {items.map((item, index) => (
            <tr key={`${index}-${item.name}`} className="border-t border-line">
              <td className="py-2 pr-4">{item.name}</td>
              <td className="py-2 font-mono text-[12px] text-muted">{item.evidence}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Section>
  )
}

type LanguagesProps = { profile: Profile }

function Languages({ profile }: LanguagesProps) {
  return (
    <Section title="Languages">
      {profile.languages.length === 0 ? (
        <p className="text-muted">No languages detected.</p>
      ) : (
        <DataTable headings={['Name', 'Files', 'Bytes']}>
          {profile.languages.map((language) => (
            <tr key={language.name} className="border-t border-line">
              <td className="py-2 pr-4">{language.name}</td>
              <td className="py-2 pr-4 font-mono">{language.files}</td>
              <td className="py-2 font-mono">{language.bytes}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Section>
  )
}

type CommandsProps = { title: string; commands: Command[] }

function Commands({ title, commands }: CommandsProps) {
  return (
    <Section title={title}>
      {commands.length === 0 ? (
        <p className="text-muted">No {title.toLowerCase()} commands detected.</p>
      ) : (
        <DataTable headings={['Command', 'Evidence']}>
          {commands.map((command, index) => (
            <tr key={`${index}-${command.command}`} className="border-t border-line">
              <td className="py-2 pr-4 font-mono text-[12px]">{command.command}</td>
              <td className="py-2 font-mono text-[12px] text-muted">{command.evidence}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Section>
  )
}

type InstructionFilesProps = { profile: Profile }

function InstructionFiles({ profile }: InstructionFilesProps) {
  return (
    <Section title="Instruction files">
      {profile.instruction_files.length === 0 ? (
        <p className="text-muted">No instruction files found.</p>
      ) : (
        <DataTable headings={['Path', 'Bytes']}>
          {profile.instruction_files.map((file) => (
            <tr key={file.path} className="border-t border-line">
              <td className="py-2 pr-4 font-mono text-[12px]">{file.path}</td>
              <td className="py-2 font-mono">{file.bytes}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Section>
  )
}

type FixCommitProps = { candidate: FixCandidate }

function FixCommit({ candidate }: FixCommitProps) {
  return (
    <li className="border-t border-line py-3">
      <p>
        <span className="font-mono" title={candidate.sha}>
          {candidate.sha.slice(0, 10)}
        </span>
        <span className="ml-3 text-muted">{candidate.date}</span>
      </p>
      <p className="mt-1 font-medium">{candidate.subject}</p>
      <p className="mt-1 text-muted">
        Score <span className="font-mono text-ink">{candidate.score}</span>
      </p>
      <div className="mt-2 flex flex-col gap-3">
        <Section title="Reasons">
          <TextList items={candidate.reasons} empty="No reasons recorded." />
        </Section>
        <Section title="Source files">
          <TextList items={candidate.source_files} empty="No source files recorded." />
        </Section>
        <Section title="Test files">
          <TextList items={candidate.test_files} empty="No test files recorded." />
        </Section>
      </div>
    </li>
  )
}

type FixCommitsProps = { candidates: FixCandidate[] }

function FixCommits({ candidates }: FixCommitsProps) {
  return (
    <Section title="Fix-commit candidates">
      <p className="mb-3 text-muted">
        Commits that look like a bug fix with tests. Each is a candidate for an evaluation task; a person decides.
      </p>
      {candidates.length === 0 ? (
        <p className="text-muted">No fix-commit candidates found.</p>
      ) : (
        <ul>
          {candidates.map((candidate) => (
            <FixCommit key={candidate.sha} candidate={candidate} />
          ))}
        </ul>
      )}
    </Section>
  )
}

type ProfileSectionsProps = { profile: Profile }

function ProfileSections({ profile }: ProfileSectionsProps) {
  return (
    <>
      <Languages profile={profile} />
      <EvidenceSection
        title="Dependency managers"
        items={profile.dependency_managers}
        empty="No dependency managers detected."
      />
      <EvidenceSection title="Test frameworks" items={profile.test_frameworks} empty="No test frameworks detected." />
      <Section title="Commands">
        <div className="flex flex-col gap-4">
          <Commands title="Build" commands={profile.commands.build} />
          <Commands title="Lint" commands={profile.commands.lint} />
          <Commands title="Test" commands={profile.commands.test} />
        </div>
      </Section>
      <InstructionFiles profile={profile} />
      <Section title="CI files">
        <TextList items={profile.ci} empty="No CI configuration found." />
      </Section>
      <FixCommits candidates={profile.fix_candidates} />
    </>
  )
}

type RepositoryIntelligenceProps = { repository: Repository }

export function RepositoryIntelligence({ repository }: RepositoryIntelligenceProps) {
  const profile = repository.profile
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header>
        <h2 className="text-[22px] font-semibold tracking-tight">Repository intelligence</h2>
        <p className="mt-1 font-medium">{repository.name}</p>
        {profile && (
          <p className="mt-1 text-muted">
            Commit <span className="break-all font-mono text-ink">{profile.commit_id}</span>
          </p>
        )}
        <p className="mt-2 text-muted">Detected from the repository's files and history. Nothing was executed.</p>
      </header>
      {profile === null ? (
        <p className="text-muted">This repository has no commit to profile.</p>
      ) : (
        <ProfileSections profile={profile} />
      )}
    </article>
  )
}
