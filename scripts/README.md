python organize_immigration_pdfs.py \
  --source "/Users/kamleshwandhare/Documents/Job Related folders/CV/Claude" \
  --target "$HOME/Documents/Immigration_File_Kamlesh_2026" \
  --log-file ~/Desktop/immigration_dry_run.log \
  --dry-run


python organize_immigration_pdfs.py \
  --source "/Users/kamleshwandhare/Documents/Delete” \
  --target "$HOME/Documents/Immigration_File_Kamlesh_2026" \
  --log-file ~/Desktop/immigration_organize.log

OR

python organize_immigration_pdfs.py --source /Users/kamleshwandhare/Documents/Delete --target "$HOME/Documents/Immigration_File_Kamlesh_2026" --log-file ~/Desktop/immigration_organize.log

CLEAN TARGET FOLDER 
find ~/Documents/Immigration_File_Kamlesh_2026 -mindepth 2 -name "*.pdf" -delete

here are the exact steps to run it for your new folder. just copy and paste these into your terminal one by one.

Step 1: Activate your virtual environment and go to where your script is (Downloads)
cd ~/Downloads
source ~/Documents/.venv-immigration/bin/activate

Step 2: Run the Dry-Run (tests it without moving anything)
python organize_immigration_pdfs.py \ --source ~/Documents/Visa/I797_ocr_only \ --target "$HOME/Documents/Immigration_File_Kamlesh_2026" \ --log-file ~/Desktop/immigration_dry_run.log \ --dry-run -v

Step 3: Check the log
open ~/Desktop/immigration_dry_run.log and see if it properly classified them or if it spit out [UNCLASSIFIED].

Step 4: Run the Actual Organizer (if the dry run looked good)
python organize_immigration_pdfs.py \
  --source "/Users/kamleshwandhare/Documents/Visa/I797" \
  --target "$HOME/Documents/Immigration_File_Kamlesh_2026" \
  --log-file ~/Desktop/immigration_organize.log