"""Start the AMT Quotation app from the project root."""
from backend.app import create_app
from backend.common.live_rates import start_scheduler

app = create_app()

# Gunicorn imports ``app:app`` instead of executing this module as __main__.
# Start the scheduler after app initialization so both entry paths refresh rates.
start_scheduler()

if __name__ == '__main__':
    print('AMT Quotation Web App running on http://127.0.0.1:5062')
    app.run(host='0.0.0.0', port=5062, debug=False, threaded=True)
