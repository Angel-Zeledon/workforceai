import { LegalPage, type LegalSection } from '@/legal/LegalPage';

const sections: LegalSection[] = [
  {
    id: 'acceptance',
    title: 'Acceptance of terms',
    body: (
      <p>
        These Terms of Use govern your access to and use of this PyCaret Studio
        instance, operated by [Operator name] (the Operator). By creating an
        account or using the service you agree to these terms. If you do not
        agree, do not use the service.
      </p>
    ),
  },
  {
    id: 'accounts',
    title: 'Accounts',
    body: (
      <p>
        You must provide accurate information and keep your credentials
        confidential. You are responsible for activity under your account and
        for the API keys you create. Tell us promptly at [Contact email] if you
        suspect unauthorised use.
      </p>
    ),
  },
  {
    id: 'acceptable-use',
    title: 'Acceptable use',
    body: (
      <>
        <p>You agree not to:</p>
        <ul className="list-disc space-y-1 pl-5">
          <li>break the law or infringe the rights of others;</li>
          <li>upload data you have no right to process, or malware;</li>
          <li>
            probe, overload or attempt to bypass the security or limits of the
            service;
          </li>
          <li>
            resell access or use the service to build a competing hosted service
            without permission.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: 'ownership',
    title: 'Your data and models',
    body: (
      <p>
        You keep all rights to the datasets you upload and the models, reports
        and other outputs you create. You grant the Operator only the limited
        right to store, process and display that content as needed to run the
        service for you. Models you export or deploy to your own infrastructure
        are yours to use under the licences of the open-source components they
        contain.
      </p>
    ),
  },
  {
    id: 'availability',
    title: 'Availability',
    body: (
      <p>
        The service is provided as is and as available. The Operator may perform
        maintenance, change or withdraw features, and does not guarantee
        uninterrupted or error-free operation. Model predictions are statistical
        estimates and must be validated before you rely on them.
      </p>
    ),
  },
  {
    id: 'termination',
    title: 'Termination',
    body: (
      <p>
        You may stop using the service and delete your account at any time from
        your account settings. The Operator may suspend or close accounts that
        breach these terms. On deletion your personal data and uploaded files
        are erased as described in the Privacy Policy.
      </p>
    ),
  },
  {
    id: 'liability',
    title: 'Limitation of liability',
    body: (
      <p>
        To the maximum extent permitted by law under [Jurisdiction], the
        Operator is not liable for indirect, incidental or consequential
        damages, or for loss of data, profits or business arising from your use
        of the service. Nothing in these terms limits liability that cannot be
        limited by law.
      </p>
    ),
  },
  {
    id: 'changes',
    title: 'Changes to these terms',
    body: (
      <p>
        We may update these terms. The Last updated date shows the current
        version. If a change is material you may be asked to accept the new
        version before continuing.
      </p>
    ),
  },
  {
    id: 'contact',
    title: 'Contact',
    body: (
      <p>
        Questions about these terms: [Contact email]. Governing law and courts:
        [Jurisdiction].
      </p>
    ),
  },
];

export function Terms() {
  return <LegalPage title="Terms of Use" sections={sections} />;
}
