"""Deterministic roadmap construction; no network or paid API required."""
from roadmap_catalog import CATALOG

LEVELS = {
    'beginner': ('Beginner', (2, 2, 2)),
    'intermediate': ('Intermediate', (1, 2, 2)),
    'advanced': ('Advanced', (1, 1, 2)),
}
WEEK_OPTIONS = (2, 4, 6, 8, 12)
MIN_HOURS = 2
MAX_HOURS = 20


def ordered_skills(values):
    allowed = set(values)
    return [skill for skill in CATALOG if skill in allowed]


def build_roadmap(skills, level, hours, weeks):
    """Schedule whole skills in dependency-friendly order within weekly budgets.

    When a complete skill cannot fit, schedule any remaining initial steps and
    explicitly list unfinished and later skill paths. No mastery is implied.
    """
    if level not in LEVELS or not MIN_HOURS <= hours <= MAX_HOURS or weeks not in WEEK_OPTIONS:
        raise ValueError('Invalid study preferences.')
    skills = ordered_skills(skills)
    if not skills:
        raise ValueError('Choose at least one supported skill.')

    schedule = [{'week': i + 1, 'hours': 0, 'tasks': []} for i in range(weeks)]
    position = 0
    next_id = 1
    scheduled_skills = []
    deferred = []
    times = LEVELS[level][1]
    for index, skill in enumerate(skills):
        path = CATALOG[skill]
        intro = {
            'beginner': f'Learn the basics of {skill}',
            'intermediate': f'Review core {skill} concepts',
            'advanced': f'Target gaps in {skill}',
        }[level]
        steps = [
            ('Learn', intro, f'Study {path.topics}. Write short notes and examples.',
             times[0], {'name': path.resource_name, 'url': path.url}),
            ('Practice', f'Practice {skill}', path.exercise, times[1], None),
            ('Project', f'Build a {skill} mini-project', path.project, times[2], None),
        ]

        # Plan the whole sequence before committing it.
        trial_position = position
        used = [week['hours'] for week in schedule]
        placements = []
        for kind, title, detail, duration, resource in steps:
            while trial_position < weeks and used[trial_position] + duration > hours:
                trial_position += 1
            if trial_position == weeks:
                break
            used[trial_position] += duration
            placements.append((trial_position, kind, title, detail, duration, resource))
        for week_index, kind, title, detail, duration, resource in placements:
            task = {
                'id': f'm{next_id}', 'skill': skill, 'kind': kind,
                'title': title, 'detail': detail, 'hours': duration,
                'resource': resource,
            }
            schedule[week_index]['tasks'].append(task)
            schedule[week_index]['hours'] += duration
            next_id += 1
        position = trial_position
        if len(placements) == len(steps):
            scheduled_skills.append(skill)
        else:
            deferred = skills[index:]
            break

    # Spare weeks are explicitly review weeks rather than padded mandatory
    # milestones or unrealistic promises of skill mastery.
    return {
        'weeks': schedule,
        'scheduled_skills': scheduled_skills,
        'deferred_skills': deferred,
        'total_hours': sum(week['hours'] for week in schedule),
    }


def task_ids(plan):
    return {task['id'] for week in plan['weeks'] for task in week['tasks']}


def summary(plan, completed):
    total = len(task_ids(plan))
    done = len(set(completed) & task_ids(plan))
    return {'total': total, 'done': done,
            'percent': (200 * done + total) // (2 * total) if total else 0}


def add_ai_tips(plan, response):
    """Accept bounded plain-text tips keyed by the existing milestone IDs.

    AI cannot override hours, tasks, resources, progress, or skill selection.
    """
    import json
    if not isinstance(response, str) or len(response) > 40000:
        raise ValueError('Invalid AI response.')
    parsed = json.loads(response)
    if not isinstance(parsed, dict) or set(parsed) != {'tips'} or not isinstance(parsed['tips'], dict):
        raise ValueError('Invalid AI response.')
    tips = parsed['tips']
    allowed = task_ids(plan)
    if not tips or not set(tips) <= allowed:
        raise ValueError('Invalid AI milestone IDs.')
    cleaned = {}
    for key, value in tips.items():
        if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 300
                or '\x00' in value):
            raise ValueError('Invalid AI tip.')
        cleaned[key] = value.strip()
    for week in plan['weeks']:
        for task in week['tasks']:
            if task['id'] in cleaned:
                task['ai_tip'] = cleaned[task['id']]
    return plan
