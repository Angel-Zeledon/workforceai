import { Link } from 'react-router-dom';
import { LegalPage, type LegalSection } from '@/legal/LegalPage';

const sections: LegalSection[] = [
  {
    id: 'controller',
    title: 'Who we are',
    body: (
      <p>
        This policy explains how [Operator name] (the Operator) handles personal
        data in this PyCaret Studio instance. Contact: [Contact email].
      </p>
    ),
  },
  {
    id: 'data',
    title: 'Data we collect',
    body: (
      <ul className="list-disc space-y-1 pl-5">
        <li>
          Account data: email address, display name, and a salted hash of your
          password.
        </li>
        <li>Content you upload: datasets and the files derived from them.</li>
        <li>
          Content you create: experiments, trained models, reports and
          deployments.
        </li>
        <li>
          Operational logs: audit events record the action, the user, a
          timestamp, the IP address and the browser user agent of the request;
          job and error logs record technical details of runs.
        </li>
      </ul>
    ),
  },
  {
    id: 'purposes',
    title: 'Why we use it and legal bases',
    body: (
      <>
        <p>
          We use data to provide the service you asked for (performance of a
          contract), to keep it secure and prevent abuse (legitimate interests),
          and to meet legal obligations. Where we rely on consent we say so at
          the point of collection and you can withdraw it.
        </p>
        <p>We do not use your data for advertising and we do not sell it.</p>
      </>
    ),
  },
  {
    id: 'retention',
    title: 'Retention',
    body: (
      <p>
        Account data and content are kept while your account is active. When you
        delete your account, your profile and the files you uploaded are erased;
        limited audit records may be kept for the period required for security
        and legal purposes. Backups are overwritten on their normal rotation.
      </p>
    ),
  },
  {
    id: 'sharing',
    title: 'Where your data goes',
    body: (
      <ul className="list-disc space-y-1 pl-5">
        <li>
          Uploaded data stays on the Operator's servers and object storage. It
          is not sent to third parties for advertising or analytics.
        </li>
        <li>
          Optional LLM providers: only when a workspace configures one, the text
          the assistant needs (for example column names or a question) is sent
          to that provider under the workspace's own credentials. Without such
          configuration nothing is sent.
        </li>
        <li>
          External deployment monitoring sends prediction data to your
          monitoring tool only when you configure an ingestion key for it.
        </li>
        <li>
          Deployment kits you download run on your own infrastructure; the
          Operator does not receive data from them.
        </li>
        <li>
          Fonts are self-hosted. The app does not load fonts or scripts from
          third-party advertising, tracking or font networks.
        </li>
      </ul>
    ),
  },
  {
    id: 'security',
    title: 'Security',
    body: (
      <p>
        Passwords are stored hashed, traffic should be served over HTTPS, access
        is controlled by workspace roles, and sensitive actions are
        audit-logged. No system is perfectly secure; we will notify affected
        users of a breach as required by law.
      </p>
    ),
  },
  {
    id: 'rights',
    title: 'Your rights',
    body: (
      <>
        <p>
          You can exercise these rights yourself in{' '}
          <Link to="/account" className="text-accent-600 hover:underline">
            your account settings
          </Link>
          :
        </p>
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Access and portability: export my data downloads your profile and
            content metadata.
          </li>
          <li>
            Rectification: edit your display name and change your password.
          </li>
          <li>
            Erasure: delete my account removes your profile and erases the files
            you uploaded.
          </li>
        </ul>
        <p>
          For anything else, including objecting to processing or complaining to
          a supervisory authority in [Jurisdiction], contact [Contact email].
        </p>
      </>
    ),
  },
  {
    id: 'transfers',
    title: 'International transfers',
    body: (
      <p>
        Data is processed where the Operator hosts this instance. If an LLM
        provider configured by a workspace is located elsewhere, data sent to it
        may leave that region; appropriate safeguards are the responsibility of
        the workspace that enables it.
      </p>
    ),
  },
  {
    id: 'children',
    title: 'Children',
    body: (
      <p>
        The service is not directed to children under 16 and we do not knowingly
        collect their data. Contact us if you believe a child has registered.
      </p>
    ),
  },
  {
    id: 'contact',
    title: 'Contact',
    body: <p>[Contact email]. Governing jurisdiction: [Jurisdiction].</p>,
  },
];

export function Privacy() {
  return <LegalPage title="Privacy Policy" sections={sections} />;
}
