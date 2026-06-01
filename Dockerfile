# --- Stage 1: Builder (Build Layer) ---
FROM python:3.10-slim AS builder

WORKDIR /app

# Install system dependencies needed for building some Python packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install dependencies
# We install to a local path to easily copy it to the next stage
COPY requirements.txt .
RUN pip install --user --no-cache-dir -r requirements.txt


# --- Stage 2: Runtime (Run Layer) ---
FROM python:3.10-slim AS runtime

WORKDIR /app

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app
# Ensure binaries installed by pip --user are in the PATH
ENV PATH=/root/.local/bin:$PATH

# Copy only the installed python packages from the builder stage
COPY --from=builder /root/.local /root/.local

# Copy the rest of the application code
COPY . .

# Create necessary directories for data and reports
RUN mkdir -p data reports

# Expose the port for Streamlit
EXPOSE 8501

# Default command: show help
ENTRYPOINT ["python", "src/main.py"]
CMD ["--help"]
