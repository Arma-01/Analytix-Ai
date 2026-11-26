import { Link } from 'react-router-dom';
import { AppShell } from '../components/layout/AppShell';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';

export function PlaceholderPage({ title, subtitle, phase, description }) {
  return (
    <AppShell title={title} subtitle={subtitle}>
      <Card className="flex flex-col gap-md max-w-2xl">
        <div className="flex items-center justify-between gap-sm">
          <h2 className="font-headline text-headline-md text-on-surface">{title}</h2>
          <Badge variant="info" icon="schedule">
            {phase}
          </Badge>
        </div>
        <p className="font-body text-body-md text-on-surface-variant">{description}</p>
        <div>
          <Link to="/">
            <Button variant="secondary" icon="arrow_back">
              Back to Dashboard
            </Button>
          </Link>
        </div>
      </Card>
    </AppShell>
  );
}
