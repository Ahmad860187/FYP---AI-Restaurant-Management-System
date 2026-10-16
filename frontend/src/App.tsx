const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

function App() {
  return (
    <main className="page-shell">
      <section className="status-card" aria-labelledby="page-title">
        <p className="eyebrow">Sprint 1 · Application foundation</p>
        <h1 id="page-title">Restaurant system foundation is running.</h1>
        <p className="intro">
          The React frontend is ready for the menu and ordering work. The API
          has a separate health endpoint so the two applications can be checked
          independently.
        </p>

        <div className="checks" aria-label="Foundation status">
          <div>
            <span aria-hidden="true">✓</span>
            <p>
              <strong>Frontend</strong>
              <small>React and TypeScript starter</small>
            </p>
          </div>
          <div>
            <span aria-hidden="true">✓</span>
            <p>
              <strong>Backend</strong>
              <small>FastAPI health response</small>
            </p>
          </div>
        </div>

        <a className="health-link" href={`${apiBaseUrl}/health`}>
          Check backend health
        </a>
      </section>
    </main>
  )
}

export default App
