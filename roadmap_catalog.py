"""Curated learning paths for the existing analyzer's recognized skills.

The content is authored for ResumeLens; resource links point to learning sites
rather than depending on dynamically generated URLs.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class SkillPath:
    resource_name: str
    url: str
    topics: str
    exercise: str
    project: str


# Foundational skills are placed before frameworks and deployment skills.
# This does not change the existing keyword scores (a set intersection).
CATALOG = {
    'Git': SkillPath('Pro Git book', 'https://git-scm.com/book/en/v2',
                     'repositories, commits, branches, merges',
                     'Create a repository, commit a change, and merge a feature branch.',
                     'Version-control a small project and write a README showing your workflow.'),
    'Linux': SkillPath('Ubuntu command-line tutorial', 'https://ubuntu.com/desktop/docs/en/latest/tutorial/the-linux-command-line-for-beginners/',
                       'navigation, file permissions, pipes, basic shell commands',
                       'Navigate folders, search files and practice permissions in a local sandbox.',
                       'Write a shell script that organizes and backs up a sample folder.'),
    'Python': SkillPath('Python tutorial', 'https://docs.python.org/3/tutorial/',
                        'types, loops, functions, collections, exceptions',
                        'Solve five short data-processing exercises using functions and lists.',
                        'Build a command-line expense or task tracker that saves a local JSON file.'),
    'Java': SkillPath('Dev.java tutorials', 'https://dev.java/learn/',
                      'types, control flow, classes, collections, exceptions',
                      'Implement classes for a student and a course, then store them in a list.',
                      'Build a console-based library or student management system.'),
    'C++': SkillPath('LearnCpp tutorials', 'https://www.learncpp.com/',
                     'variables, functions, classes, references, standard containers',
                     'Write functions that sort and search a vector; test empty and duplicate cases.',
                     'Build a command-line inventory tracker using classes and vectors.'),
    'C#': SkillPath('Microsoft C# documentation', 'https://learn.microsoft.com/en-us/dotnet/csharp/',
                    'types, methods, classes, collections, LINQ',
                    'Create classes for products and filter a collection with LINQ.',
                    'Build a console-based book catalog or budgeting tool.'),
    'HTML': SkillPath('MDN HTML learning module', 'https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content',
                      'semantic elements, headings, links, accessible forms',
                      'Construct a form with correctly associated labels and semantic headings.',
                      'Build a structured personal portfolio page with accessible contact information.'),
    'CSS': SkillPath('MDN CSS learning module', 'https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics',
                     'selectors, box model, flexbox, grid, responsive styles',
                     'Style a card layout and test it on narrow and wide screens.',
                     'Create a responsive student dashboard layout from a plain HTML page.'),
    'JavaScript': SkillPath('MDN JavaScript Guide', 'https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide',
                            'functions, arrays, DOM events, promises, error handling',
                            'Build a small list that adds, filters and deletes entries with DOM events.',
                            'Build a searchable task tracker with local browser storage.'),
    'TypeScript': SkillPath('TypeScript handbook', 'https://www.typescriptlang.org/docs/handbook/intro.html',
                            'type annotations, interfaces, unions, generics',
                            'Convert a small JavaScript utility to typed functions and interfaces.',
                            'Create a typed task-tracker data model and validation module.'),
    'SQL': SkillPath('PostgreSQL SQL tutorial', 'https://www.postgresql.org/docs/current/tutorial-sql.html',
                     'SELECT, filtering, joins, grouping, constraints',
                     'Query a small sample database with JOIN and GROUP BY.',
                     'Design a student-course database and write a set of reporting queries.'),
    'Excel': SkillPath('Microsoft Excel help', 'https://support.microsoft.com/en-us/excel',
                       'formulas, tables, sorting, pivot tables, charts',
                       'Clean a small fictional dataset and summarize it in a pivot table.',
                       'Build an expense or sales dashboard with formulas and a chart.'),
    'Figma': SkillPath('Figma Help Center', 'https://help.figma.com/hc/en-us/categories/360002051613',
                       'frames, auto layout, components, prototyping',
                       'Design a reusable button and input component with auto layout.',
                       'Create and prototype a mobile job application tracker.'),
    'Pandas': SkillPath('pandas getting started', 'https://pandas.pydata.org/docs/getting_started/index.html',
                        'DataFrames, missing values, filtering, grouping, CSV input/output',
                        'Clean and aggregate a small public or fictional CSV dataset.',
                        'Create a reproducible notebook analyzing student or sales data.'),
    'PostgreSQL': SkillPath('PostgreSQL tutorial', 'https://www.postgresql.org/docs/current/tutorial.html',
                            'tables, keys, transactions, indexing, query plans',
                            'Create related tables and test a transaction and an index.',
                            'Build the database for a simple job application tracker.'),
    'MongoDB': SkillPath('MongoDB manual', 'https://www.mongodb.com/docs/manual/tutorial/',
                         'documents, collections, CRUD, indexes, data modeling',
                         'Insert sample documents and query and update them locally.',
                         'Design a document database for a notes or project tracker.'),
    'React': SkillPath('React Learn', 'https://react.dev/learn',
                       'components, props, state, events, lists',
                       'Make a reusable form component and manage its state.',
                       'Build a responsive task or application tracker with React.'),
    'Node.js': SkillPath('Node.js Learn', 'https://nodejs.org/en/learn',
                         'runtime, modules, async I/O, HTTP, npm',
                         'Create a local HTTP server that returns JSON.',
                         'Build a small REST API for a notes application.'),
    'Flask': SkillPath('Flask tutorial', 'https://flask.palletsprojects.com/en/stable/tutorial/',
                       'routes, templates, forms, validation, database access',
                       'Create a route and template, then validate a form submission.',
                       'Build a small Flask student management or task tracker with SQLite.'),
    'Django': SkillPath('Django tutorial', 'https://docs.djangoproject.com/en/stable/intro/tutorial01/',
                        'projects, apps, URLs, models, views, templates',
                        'Create a model and display its records using a view and template.',
                        'Build a simple Django blog with authenticated editing.'),
    'Docker': SkillPath('Docker Get Started', 'https://docs.docker.com/get-started/',
                        'images, containers, Dockerfiles, volumes, ports',
                        'Build a local image and run a container with a mapped port.',
                        'Containerize a small web application and document how to run it.'),
    'AWS': SkillPath('AWS Getting Started', 'https://aws.amazon.com/getting-started/',
                     'cloud fundamentals, compute, storage, IAM, costs',
                     'Draw an architecture diagram and explain least-privilege permissions.',
                     'Design an example deployment on paper or in an authorized sandbox; check costs before provisioning cloud resources.'),
}

SKILLS = list(CATALOG)
