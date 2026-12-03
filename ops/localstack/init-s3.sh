#!/bin/sh
# Runs when LocalStack is ready: the bucket the adapter expects (S3_BUCKET, default "aravali").
awslocal s3 mb s3://aravali
