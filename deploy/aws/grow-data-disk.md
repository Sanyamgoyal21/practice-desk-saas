# Growing storage without changing the URL

Uploaded files live on a separate EBS volume mounted at `/data`. To give it more space (no downtime, same IP and URL):

1. AWS console → EC2 → Volumes → the volume tagged `practice-desk-data` → **Modify** → new size → Modify.
   (CLI: `aws ec2 modify-volume --volume-id <vol-id> --size <GiB>`)
2. Once its state shows `optimizing` or `completed`, on the server:
   ```bash
   sudo xfs_growfs /data
   df -h /data
   ```

More CPU/RAM: stop the instance, change the instance type, start it again. The Elastic IP and the URL stay the same.
