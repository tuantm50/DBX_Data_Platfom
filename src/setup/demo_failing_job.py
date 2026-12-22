# Databricks notebook source
# Demo only: fails on purpose so the audit's job-failure-rate check (OP03, system.lakeflow) has failed runs to report.
# Run it a few times: databricks bundle run job_demo_failing
raise RuntimeError("Planned failure for the data audit demo (dp_demo_failing)")
