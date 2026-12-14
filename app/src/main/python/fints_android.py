"""JSON bridge for the native standalone app. No server, PIN persistence or banking writes."""
import json
from fints_readonly import Manager, configuration

manager = Manager()
OWNER = 'private-device'


def invoke(action, payload):
    try:
        data = json.loads(payload)
        if action == 'validate':
            result = configuration(data)
        elif action == 'start':
            result = {'job_id':manager.start(OWNER,data['id'],data['config'],data['pin'],data['start_date'],data['end_date'])}
        else:
            job = manager.get(OWNER, data['job_id'])
            if action == 'status':
                with job.condition:
                    result = job.state
            elif action == 'answer':
                job.answer(data)
                result = {'ok':True}
            elif action == 'cancel':
                job.cancel()
                result = {'ok':True}
            else:
                raise ValueError('Unbekannte FinTS-Anfrage.')
        return json.dumps(result)
    except (ValueError, KeyError, TypeError):
        return json.dumps({'error':'FinTS-Eingaben oder Sitzung ungültig. Bitte prüfen und erneut starten.'})
